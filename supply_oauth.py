"""国内单件查价。授权只在本次调用中有效，不缓存或自动扩权。"""

import base64
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
from http.client import HTTPSConnection
from http.server import BaseHTTPRequestHandler
import json
import os
import re
import secrets
import socket
from socketserver import TCPServer, ThreadingMixIn
import ssl
import threading
import time
from urllib.parse import parse_qs, urlencode, urlsplit


_AUTH = "passport.jlc.com"
_AGENT = "agent.szlcsc.com"
_ISSUER = "https://" + _AUTH
_RESOURCE = "https://" + _AGENT + "/mcp"
_SCOPE = "mcp:invoke"
_VERSION = "2025-11-25"
_TOOL = "get_component_detail"
_DISCOVERY = "/.well-known/oauth-authorization-server"
_MAX_BYTES = 2_000_000
_WAIT = 600


class _Invalid(Exception):
    """不携带服务端原文。"""


class _Denied(Exception):
    pass


def _check(ok):
    if not ok:
        raise _Invalid()


def _unique(items):
    obj = dict(items)
    _check(len(obj) == len(items))
    return obj


def _reject(_):
    raise _Invalid()


def _decode(raw):
    data = json.loads(raw.decode("utf-8"), parse_float=Decimal, parse_constant=_reject,
                      object_pairs_hook=_unique)
    _check(isinstance(data, dict))
    return data


def _receive(response, request_id):
    kind = response.headers.get_content_type()
    if kind == "application/json":
        raw = response.read(_MAX_BYTES + 1)
        _check(len(raw) <= _MAX_BYTES and response.length in (None, 0))
        return _decode(raw)
    _check(request_id is not None and kind == "text/event-stream")
    remaining, parts = _MAX_BYTES, []
    deadline = time.monotonic() + 25
    while remaining > 0 and time.monotonic() < deadline:
        raw = response.readline(remaining + 1)
        remaining -= len(raw)
        _check(raw and remaining >= 0)
        line = raw.rstrip(b"\r\n")
        if line.startswith(b"data:"):
            parts.append(line[5:].lstrip(b" "))
        elif not line and parts:
            if any(parts):
                data = _decode(b"\n".join(parts))
                # 忽略无 id 的进度通知，绝不执行服务器发来的请求。
                if "id" in data:
                    return data
                _check(data.get("jsonrpc") == "2.0" and "method" in data)
            parts.clear()
    raise _Invalid()


def _exchange(path, payload=None, *, headers=None):
    """只允许四条固定路径。无系统代理、重定向、Cookie、TLS 密钥日志或重试。"""
    agent = path == "/mcp"
    _check(path in (_DISCOVERY, "/oauth/register", "/oauth/token", "/mcp"))
    _check((headers is not None) == agent and (payload is None) == (path == _DISCOVERY))
    fields = {"Accept": "application/json"}
    body = None
    if path == "/oauth/token":
        fields["Content-Type"] = "application/x-www-form-urlencoded"
        body = urlencode(payload).encode("ascii")
    elif payload is not None:
        fields["Content-Type"] = "application/json"
        body = json.dumps(payload, allow_nan=False).encode("utf-8")
    if agent:
        fields["Accept"] += ", text/event-stream"
        fields.update(headers)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_default_certs()
    conn = HTTPSConnection(_AGENT if agent else _AUTH, timeout=25, context=context)
    try:
        conn.set_debuglevel(0)
        conn.request("GET" if payload is None else "POST", path, body, fields)
        with conn.getresponse() as response:
            if response.status in (401, 403):
                raise _Denied()
            if agent and "id" not in payload:
                _check(200 <= response.status < 300)
                return None, None
            _check(response.status == 200 or (path == "/oauth/register" and response.status == 201))
            obj = _receive(response, payload.get("id") if agent else None)
            sid = response.getheader("Mcp-Session-Id") if agent else None
            if sid is not None:
                _check(re.fullmatch(r"[!-~]{1,1024}", sid))
            return obj, sid
    finally:
        conn.close()


def _metadata():
    doc, _ = _exchange(_DISCOVERY)
    _check(doc.get("issuer") == _ISSUER)
    for key, suffix in (("registration_endpoint", "register"), ("authorization_endpoint", "authorize"),
                        ("token_endpoint", "token")):
        _check(doc.get(key) == _ISSUER + "/oauth/" + suffix)
    methods = doc.get("code_challenge_methods_supported")
    _check(isinstance(methods, list) and "S256" in methods)


def _callback(target, state):
    _check(target.startswith("/callback?") and "#" not in target and len(target) <= 16384)
    values = parse_qs(urlsplit(target).query, keep_blank_values=True, max_num_fields=12,
                      strict_parsing=True, errors="strict")
    _check(all(len(v) == 1 for v in values.values()))
    _check(secrets.compare_digest(values.get("state", [""])[0].encode(), state.encode()))
    _check(values.get("iss", [_ISSUER]) == [_ISSUER])
    if "error" in values:
        raise _Denied()
    code = values.get("code", [""])[0]
    _check(re.fullmatch(r"[!-~]{1,8192}", code))
    return code


class _Loopback(ThreadingMixIn, TCPServer):
    allow_reuse_address = False
    daemon_threads = True

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def get_request(self):
        client, addr = super().get_request()
        client.settimeout(2)
        return client, addr

    def handle_error(self, request, client_address):
        # 浏览器断连或畸形输入不应触发含授权码的回溯。
        pass


class _Return(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send_error(self, code, *args, **kwargs):
        self._reply(400)

    def _reply(self, status, location=None):
        self.send_response(status)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        if location:
            self.send_header("Location", location)
        self.end_headers()
        if status == 200:
            text = "已取消授权，可关闭此页。" if self.server.denied else "已收到授权回调，可以关闭此页。请在本机查看查询结果。"
            self.wfile.write(text.encode())
            self.wfile.flush()

    def do_GET(self):
        gate = self.server
        if self.client_address[0] != "127.0.0.1" or self.headers.get_all("Host") != [gate.host]:
            return self._reply(403)
        if self.path == "/done" and gate.ready.is_set():
            status = self._reply(200)
            gate.displayed.set()
            return status
        if self.path == "/start":
            with gate.lock:
                if self.headers.get("Sec-Fetch-Site", "none") != "none":
                    return self._reply(403)
                if gate.started:
                    return self._reply(404)
                gate.started = True
                url, gate.destination = gate.destination, None
            return self._reply(302, url)
        if not gate.started or not self.path.startswith("/callback?"):
            return self._reply(404)
        try:
            code = _callback(self.path, gate.state)
        except _Denied:
            code = None
        except (ValueError, _Invalid):
            return self._reply(400)
        # 并发到达的重复回调只显示完成页，不再次接受或兑换授权码。
        digest = hashlib.sha256(self.path.encode()).digest() if code else None
        with gate.lock:
            if gate.ready.is_set():
                if not digest or gate.denied or not secrets.compare_digest(gate.digest, digest):
                    return self._reply(400)
            else:
                gate.code, gate.digest, gate.denied = code, digest, code is None
                gate.ready.set()
        return self._reply(303, "/done")


def _until(event, seconds):
    deadline = time.monotonic() + seconds
    while not event.is_set():
        left = deadline - time.monotonic()
        if left <= 0:
            return False
        event.wait(min(0.25, left))
    return True


@contextmanager
def _listener(gate):
    gate.lock = threading.Lock()
    gate.ready, gate.displayed = threading.Event(), threading.Event()
    worker = threading.Thread(target=gate.serve_forever, args=(0.1,), daemon=True)
    worker.start()
    interrupted = False
    try:
        # 仅向 Windows 默认浏览器传本机入口，不信任 BROWSER 指定的命令。
        os.startfile("http://" + gate.host + "/start")
        if not _until(gate.ready, _WAIT):
            raise TimeoutError()
        if gate.denied:
            raise _Denied()
        with gate.lock:
            code, gate.code = gate.code, None
        yield code
    except KeyboardInterrupt:
        interrupted = True
        raise
    finally:
        try:
            if not interrupted and gate.ready.is_set():
                # 在整个查询期间服务 /done，尚未收到浏览器请求时另等最多三分钟。
                if _until(gate.displayed, 185):
                    time.sleep(5)
        finally:
            gate.shutdown()
            worker.join()


@contextmanager
def _authorize():
    _metadata()
    with _Loopback(("127.0.0.1", 0), _Return) as gate:
        gate.host = "127.0.0.1:" + str(gate.server_address[1])
        redirect = "http://" + gate.host + "/callback"
        registration = dict(client_name="EMR single component lookup", scope=_SCOPE,
                            redirect_uris=[redirect], token_endpoint_auth_method="none",
                            grant_types=["authorization_code"], response_types=["code"])
        client, _ = _exchange("/oauth/register", registration)
        for field in ("scope", "token_endpoint_auth_method", "redirect_uris", "grant_types", "response_types"):
            _check(client.get(field, registration[field]) == registration[field])
        _check(not client.get("client_secret") and re.fullmatch(r"[!-~]{1,512}", client["client_id"]))
        common = dict(redirect_uri=redirect, resource=_RESOURCE, client_id=client["client_id"])
        verifier = secrets.token_urlsafe(64)
        digest = hashlib.sha256(verifier.encode("ascii")).digest()
        challenge = base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")
        gate.state = secrets.token_urlsafe(32)
        gate.code = None
        gate.denied = gate.started = False
        gate.destination = _ISSUER + "/oauth/authorize?" + urlencode(dict(
            **common, response_type="code", scope=_SCOPE, state=gate.state,
            code_challenge_method="S256", code_challenge=challenge))
        with _listener(gate) as code:
            response, _ = _exchange("/oauth/token", dict(**common, grant_type="authorization_code",
                                                        code=code, code_verifier=verifier))
            _check(response["token_type"].lower() == "bearer" and response.get("scope", _SCOPE) == _SCOPE)
            _check("error" not in response and re.fullmatch(r"[a-zA-Z0-9._~+/-]{1,16384}={0,2}", response["access_token"]))
            yield response["access_token"]


def _detail(access, number):
    headers = {"Authorization": "Bearer " + access}
    seq = 0

    def request(method, params):
        nonlocal seq
        msg = dict(jsonrpc="2.0", method=method, params=params)
        if method != "notifications/initialized":
            seq += 1
            msg["id"] = seq
        obj, session = _exchange("/mcp", msg, headers=headers.copy())
        if "id" not in msg:
            return
        if session is not None:
            if method == "initialize":
                headers["Mcp-Session-Id"] = session
            else:
                _check(session == headers.get("Mcp-Session-Id"))
        _check(obj.get("jsonrpc") == "2.0" and type(obj.get("id")) is int and obj["id"] == seq)
        _check("method" not in obj and "error" not in obj and isinstance(obj.get("result"), dict))
        return obj["result"]

    info = request("initialize", dict(protocolVersion=_VERSION, capabilities={},
                                      clientInfo={"name": "EMR", "version": "0.4.0"}))
    _check(info.get("protocolVersion") == _VERSION)
    headers["MCP-Protocol-Version"] = _VERSION
    request("notifications/initialized", {})
    params, cursors, selected = {}, set(), None
    for _ in range(5):
        page = request("tools/list", params)
        _check(isinstance(page.get("tools"), list))
        for spec in page["tools"]:
            if spec.get("name") == _TOOL:
                _check(selected is None)
                selected = spec
        cursor = page.get("nextCursor")
        if cursor is None or cursor == "":
            break
        _check(isinstance(cursor, str) and len(cursor) <= 4096 and cursor not in cursors)
        cursors.add(cursor)
        params = {"cursor": cursor}
    else:
        raise _Invalid()
    _check(selected is not None)
    hints = selected["annotations"]
    _check(hints.get("readOnlyHint") is True and hints.get("destructiveHint", False) is False)
    schema = selected["inputSchema"]
    _check(schema.get("type") == "object" and schema.get("required") == ["product_code"])
    _check(schema["properties"]["product_code"].get("type") == "string")
    payload = request("tools/call", {"name": _TOOL, "arguments": {"product_code": number}})
    _check(payload.get("isError", False) is False)
    return payload, headers.get("Mcp-Session-Id")


def lookup(number, qty):
    """只返回详情模块投影后的公开字段，任何外部错误均不复述原文。"""
    if not isinstance(number, str) or not re.fullmatch("C[0-9]{1,32}", number) or type(qty) is not int or not 1 <= qty <= 2147483647:
        raise ValueError("请核对国内单料编号和件数")
    if not hasattr(os, "startfile"):
        raise ValueError("本人交互授权仅支持 Windows 本机桌面，请用 supply import 导入国内快照")
    try:
        from supply_detail import normalize
        with _authorize() as access:
            payload, sid = _detail(access, number)
            queried_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        result = normalize(payload, number, qty, queried_at)
        _check(isinstance(result, dict) and result.get("market") == "domestic"
               and result.get("lcsc") == number and result.get("source_status") == "live")
        rendered = json.dumps(result, ensure_ascii=False, allow_nan=False)
        _check(access not in rendered and (not sid or sid not in rendered))
        return result
    except _Denied:
        reason = "国内授权被拒或已失效"
    except TimeoutError:
        reason = "国内授权或查询超时"
    except KeyboardInterrupt:
        reason = "已中止国内授权或查询"
    except Exception:
        reason = "国内授权、只读工具或商品详情校验失败"
    raise ValueError(reason + "，未采用报价。可用 supply import 导入国内快照")
