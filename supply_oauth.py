"""国内供货查询。默认仅本次授权。显式指定独立缓存时只复用，绝不再次弹窗。"""

import base64
import supply_mcp as mcp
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


def _decode(raw, quote=False):
    try:
        data = json.loads(raw.decode("utf-8"), parse_float=Decimal, parse_constant=_reject,
                          object_pairs_hook=_unique)
    except (ValueError, RecursionError, ArithmeticError):
        data = None
    _check(isinstance(data, dict))
    if quote:
        # 试算在传输解析层投影。错误、附加字段及 URL 不随响应返回。
        if "id" not in data:
            _check(data.get("jsonrpc") == "2.0" and "method" in data)
            return {"jsonrpc": "2.0", "method": "progress"}
        _check(data.get("jsonrpc") == "2.0" and type(data["id"]) is int)
        _check("error" not in data and "method" not in data and "result" in data)
        projected = mcp.parse_quote(data["result"])
        mcp.safe_projection(projected, data)
        return {"jsonrpc": "2.0", "id": data["id"], "result": projected}
    return data


def _receive(response, request_id, quote=False):
    kind = response.headers.get_content_type()
    if kind == "application/json":
        raw = response.read(_MAX_BYTES + 1)
        _check(len(raw) <= _MAX_BYTES and response.length in (None, 0))
        return _decode(raw, quote)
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
                data = _decode(b"\n".join(parts), quote)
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
    if agent and "EMR_DOMESTIC_CACHE" in os.environ:
        method = payload.get("method")
        _check(method in {"initialize", "notifications/initialized", "tools/list", "tools/call"})
        if method == "tools/call":
            _check(payload["params"]["name"] in {mcp.DETAIL, mcp.BATCH, mcp.ALTS, mcp.MATCH})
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
            quote = agent and payload.get("method") == "tools/call" and payload["params"]["name"] == mcp.QUOTE
            obj = _receive(response, payload.get("id") if agent else None, quote)
            sid = response.getheader("Mcp-Session-Id") if agent else None
            if sid is not None:
                _check(re.fullmatch(r"[!-~]{1,1024}", sid))
                if quote:
                    _check(sid == headers.get("Mcp-Session-Id"))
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
    grants = doc.get("grant_types_supported")
    return isinstance(grants, list) and "refresh_token" in grants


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
        if getattr(gate, "opened", None):
            gate.opened()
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
def _authorize(cache=None, opened=None):
    refresh = _metadata() and cache is not None
    grants = ["authorization_code"] + (["refresh_token"] if refresh else [])
    with _Loopback(("127.0.0.1", 0), _Return) as gate:
        gate.host = "127.0.0.1:" + str(gate.server_address[1])
        redirect = "http://" + gate.host + "/callback"
        registration = dict(client_name="EMR component lookup", scope=_SCOPE,
                            redirect_uris=[redirect], token_endpoint_auth_method="none",
                            grant_types=grants, response_types=["code"])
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
        gate.opened = opened
        with _listener(gate) as code:
            response, _ = _exchange("/oauth/token", dict(**common, grant_type="authorization_code",
                                                        code=code, code_verifier=verifier))
            _check(response["token_type"].lower() == "bearer" and response.get("scope", _SCOPE) == _SCOPE)
            _check("error" not in response and re.fullmatch(r"[a-zA-Z0-9._~+/-]{1,16384}={0,2}", response["access_token"]))
            if cache is not None:
                import supply_cache
                supply_cache.save(cache, common["client_id"], response)
            yield response["access_token"]


@contextmanager
def _access():
    if "EMR_DOMESTIC_CACHE" in os.environ:
        import supply_cache
        yield supply_cache.reuse(os.environ["EMR_DOMESTIC_CACHE"], _exchange)
    else:
        with _authorize() as access:
            yield access


def _query(access, codes, qty, delivery, quote, alternatives, limit, by_model):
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
        result = obj["result"]
        if method == "tools/call" and params["name"] == mcp.QUOTE and not isinstance(result, mcp.QuoteRows):
            # 传输替身也必须经相同的安全投影。
            result = mcp.parse_quote(result)
            mcp.safe_projection(result, obj)
        return result

    info = request("initialize", dict(protocolVersion=_VERSION, capabilities={},
                                      clientInfo={"name": "EMR", "version": "0.8.0"}))
    _check(info.get("protocolVersion") in ("2025-06-18", _VERSION))
    headers["MCP-Protocol-Version"] = info["protocolVersion"]
    request("notifications/initialized", {})
    details = mcp.DETAIL if len(codes) == 1 else mcp.BATCH
    needed = {mcp.ALTS if alternatives else details}
    if delivery:
        needed.add(mcp.MATCH)
    if alternatives and by_model:
        needed.add(mcp.DETAIL)
    # Defer legacy tool selection until all pages have supplied the detail declaration.
    legacy = []
    params, cursors, selected = {}, set(), {}
    for _ in range(5):
        page = request("tools/list", params)
        _check(isinstance(page.get("tools"), list))
        for spec in page["tools"]:
            if spec.get("name") in needed:
                _check(spec["name"] not in selected)
                mcp.check_tool(spec, limit)
                selected[spec["name"]] = "required" not in spec["inputSchema"]
            elif quote and spec.get("name") == mcp.QUOTE:
                legacy.append(spec)
        cursor = page.get("nextCursor")
        if cursor is None or cursor == "":
            break
        _check(isinstance(cursor, str) and len(cursor) <= 4096 and cursor not in cursors)
        cursors.add(cursor)
        params = {"cursor": cursor}
    else:
        raise _Invalid()
    _check(selected.keys() == needed)
    if by_model:
        mcp.check(selected[details] and (not alternatives or selected[mcp.ALTS]), "required_missing_target")
    readonly = selected.get(details, False)
    if quote and not readonly:
        mcp.check("EMR_DOMESTIC_CACHE" not in os.environ, "缓存模式仅支持国内只读阶梯价")
        _check(len(legacy) == 1)
        mcp.check_tool(legacy[0], limit)
        selected[mcp.QUOTE] = False

    def call(name, arguments):
        _check(name in selected)
        del selected[name]
        payload = request("tools/call", {"name": name, "arguments": arguments})
        if name != mcp.QUOTE:
            _check(payload.get("isError", False) is False)
        return payload

    def now():
        return datetime.now(timezone.utc).isoformat(timespec="seconds")

    sid = headers.get("Mcp-Session-Id")
    target = {"model" if by_model else "product_code": codes[0]}
    if not alternatives or by_model:
        if details == mcp.DETAIL:
            from supply_detail import normalize
            payload = call(details, target)
            if by_model:
                rows = [normalize(payload, None, qty, now(), model=codes[0])]
            else:
                rows = [normalize(payload, codes[0], qty, now())]
        else:
            payload = call(details, {"models" if by_model else "product_codes": codes})
            rows = mcp.batch(payload, codes, qty, now(), by_model=by_model)
        mcp.safe_projection(rows, payload)
        if by_model:
            mcp.check([row["mpn"] for row in rows] == codes, "国内型号不匹配")
            codes = [row["lcsc"] for row in rows]
            mcp.validate_codes(codes)
        for row, code in zip(rows, codes, strict=True):
            mcp.check(row.get("market") == "domestic" and row.get("lcsc") == code
                      and row.get("source_status") == "live", "国内编号或来源不匹配")
    if alternatives:
        args = target.copy()
        if limit is not None:
            args["limit"] = limit
        response = call(mcp.ALTS, args)
        report = mcp.alternatives(response, codes[0], now())
        if by_model:
            report["mpn"] = target["model"]
            mcp.safe_projection(report, payload)
        mcp.safe_projection(report, response)
        return report, sid

    if delivery:
        matched = call(mcp.MATCH, {"querys": codes})
        mcp.delivery(matched, rows)
        mcp.safe_projection(rows, matched)
        mcp.safe_projection(rows, payload)
    if quote and (readonly or any(row.get("detail_format") == "productVO" for row in rows)):
        mcp.check(all(row.get("quote_source") == "readonly_tiers" for row in rows),
                  "只读完整阶梯、库存或购买规则待核，未采用高量价")
    elif quote:
        with mcp.protect_rows(rows):
            prices = call(mcp.QUOTE, mcp.spot(rows))
        mcp.apply_quote(prices, rows)
        stamp = now()
        for row in rows:
            row.update(queried_at=stamp, quoted_on=stamp[:10])
    if len(rows) == 1:
        return rows[0], sid
    report = dict(market="domestic", source_status="live", items=rows)
    if all(row.get("quote_source") == "readonly_tiers" for row in rows):
        report["quote_source"] = "readonly_tiers"
    return report, sid


def lookup(number, qty, *, delivery=False, quote=False, alternatives=False, limit=None, by_model=False):
    """校验本次选择，仅返回投影结果。捕获外部错误后在异常处理器之外生成中文原因。"""
    codes = [number] if type(number) is str else number
    if type(by_model) is not bool:
        raise ValueError("请核对型号选择")
    if by_model:
        mcp.validate_models(codes)
    else:
        mcp.validate_codes(codes)
    if (type(qty) is not int or not 1 <= qty <= 2147483647
            or any(type(value) is not bool for value in (delivery, quote, alternatives))
            or alternatives and (len(codes) != 1 or quote or delivery)
            or limit is not None and (not alternatives or type(limit) is not int or not 1 <= limit <= 99)):
        raise ValueError("请核对国内查询参数")
    if not hasattr(os, "startfile"):
        raise ValueError("本人交互授权仅支持 Windows 本机桌面，请用 supply import 导入国内快照")
    try:
        with _access() as access:
            result, sid = _query(access, codes, qty, delivery, quote, alternatives, limit, by_model)
        rendered = json.dumps(result, ensure_ascii=False, allow_nan=False)
        _check(access not in rendered and (not sid or sid not in rendered))
        return result
    except _Denied:
        reason = "国内授权被拒或已失效"
    except TimeoutError:
        reason = "国内授权或查询超时"
    except KeyboardInterrupt:
        reason = "已中止国内授权或查询"
    except mcp.Rejected as exc:
        reason = str(exc)
    except Exception:
        reason = "国内授权、工具、商品编号或详情校验失败"
    raise ValueError(reason + "，未采用报价。可用 supply import 导入国内快照")


