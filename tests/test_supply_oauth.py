"""只通过内存模拟浏览器、回环、认证与 MCP，不注册客户端或发请求。"""

import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime
from decimal import Decimal
from email.message import Message
import hashlib
from io import BytesIO, StringIO
import json
import secrets
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlencode, urlsplit

import emr
import supply_detail
import supply_live
import supply_oauth as api


class DomesticTests(unittest.TestCase):
    def setUp(self):
        self.browser = self.enterContext(patch.object(api.os, "startfile", create=True))
        self.https = self.enterContext(patch.object(api, "HTTPSConnection", side_effect=AssertionError))
        self.loop = self.enterContext(patch.object(api, "_Loopback"))
        self.env = self.enterContext(patch.object(supply_live, "getenv", side_effect=AssertionError))
        self.foreign = self.enterContext(patch.object(supply_live, "HTTPSConnection", side_effect=AssertionError))
        self.normalize = supply_detail.normalize
        self.details = self.enterContext(patch.object(supply_detail, "normalize"))
        self.details.return_value = dict(market="domestic", source_status="live", lcsc="C00012")
        self.access, self.sid, self.code, self.client = [secrets.token_urlsafe(30) for _ in range(4)]
        self.gate = SimpleNamespace(server_address=("127.0.0.1", 12345))
        self.loop.return_value.__enter__.return_value = self.gate
        self.browser.side_effect = self.complete
        self.gate.shutdown = Mock()
        self.gate.serve_forever = Mock()
        self.sleep = self.enterContext(patch.object(api.time, "sleep"))
        self.doc = dict(issuer=api._ISSUER, registration_endpoint=api._ISSUER + "/oauth/register",
                        token_endpoint=api._ISSUER + "/oauth/token",
                        authorization_endpoint=api._ISSUER + "/oauth/authorize",
                        code_challenge_methods_supported=["S256"])
        self.registration = dict(client_id=self.client)
        self.token = dict(token_type="Bearer", access_token=self.access, scope="mcp:invoke")
        self.spec = dict(name="get_component_detail", annotations=dict(readOnlyHint=True),
                         inputSchema=dict(type="object", required=["product_code"],
                                          properties={"product_code": {"type": "string"}}))
        self.pages = [dict(tools=[self.spec])]
        self.detail = {"content": [{"type": "text", "text": self.access}]}
        self.exchange = self.enterContext(patch.object(api, "_exchange", side_effect=self.reply))
        self.version = "2025-11-25"
        self.mismatch = False
        self.error = False

    def complete(self, _):
        self.gate.code = self.code
        self.gate.ready.set()
        self.gate.displayed.set()

    def reply(self, path, payload=None, *, headers=None):
        if path == api._DISCOVERY:
            return self.doc, None
        if path == "/oauth/register":
            return self.registration, None
        if path == "/oauth/token":
            return self.token, None
        self.assertEqual(path, "/mcp")
        method = payload["method"]
        if method == "notifications/initialized":
            return None, None
        if method == "initialize":
            result = dict(protocolVersion=self.version)
        elif method == "tools/list":
            result = self.pages.pop(0)
        else:
            self.assertEqual(method, "tools/call")
            result = self.detail
        msg = dict(jsonrpc="2.0", result=result, id=payload["id"] if not self.mismatch else True)
        if self.error:
            msg["error"] = {"message": self.access}
        return msg, self.sid if method == "initialize" else None

    def invoke(self, *options, rc=2):
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            status = emr.main(["supply", "live", "--lcsc", "C00012", "--qty", "9", *options])
        for value in (self.access, self.code, self.sid, self.client):
            self.assertFalse(value in out.getvalue() + err.getvalue())
        self.assertEqual(err.getvalue(), "")
        self.assertEqual(status, rc)
        self.env.assert_not_called()
        self.foreign.assert_not_called()
        self.https.assert_not_called()
        return json.loads(out.getvalue())

    def test_default_and_market_conflict_never_authorize(self):
        for flags in [(), ("--market", "domestic"), ("--market", "international", "--authorize"),
                      ("--authorize", "--authorize"), ("--auth",), ("--authorize", "--qty", "1"),
                      ("--authorize", "--lcsc", "C12"), ("--authorize", "--market", "other")]:
            self.invoke(*flags)
        self.browser.assert_not_called()
        self.exchange.assert_not_called()
        self.loop.assert_not_called()

    def test_explicit_browser_registration_and_pkce(self):
        self.invoke("--authorize", rc=0)
        self.loop.assert_called_once_with(("127.0.0.1", 0), api._Return)
        self.browser.assert_called_once_with("http://127.0.0.1:12345/start")
        target = urlsplit(self.gate.destination)
        self.assertEqual((target.scheme, target.netloc, target.path),
                         ("https", "passport.jlc.com", "/oauth/authorize"))
        params = parse_qs(target.query)
        self.assertEqual(params["code_challenge_method"], ["S256"])
        self.assertEqual(params["scope"], ["mcp:invoke"])
        self.assertTrue(params["state"] == [self.gate.state] and len(self.gate.state) >= 40)
        reg, token = [call.args[1] for call in self.exchange.call_args_list[1:3]]
        self.assertEqual(reg["token_endpoint_auth_method"], "none")
        self.assertEqual(reg["grant_types"], ["authorization_code"])
        self.assertEqual(reg["redirect_uris"], ["http://127.0.0.1:12345/callback"])
        self.assertEqual(reg["redirect_uris"], params["redirect_uri"])
        for key in ("client_id", "redirect_uri", "resource"):
            self.assertTrue(params[key] == [token[key]])
        self.assertEqual(params["resource"], ["https://agent.szlcsc.com/mcp"])
        self.assertTrue(token["code"] == self.code)
        verifier = token["code_verifier"]
        digest = hashlib.sha256(verifier.encode()).digest()
        self.assertTrue(params["code_challenge"] == [base64.urlsafe_b64encode(digest).decode().rstrip("=")])
        self.assertFalse(verifier in target.query)
        self.loop.return_value.__exit__.assert_called_once()
        self.gate.shutdown.assert_called_once()
        self.gate.serve_forever.assert_called_once()
        self.sleep.assert_called_once_with(5)

    def test_single_lookup_and_raw_result_contract(self):
        self.pages.insert(0, {"tools": [], "nextCursor": secrets.token_urlsafe()})
        self.invoke("--market", "domestic", "--authorize", rc=0)
        rpc = self.exchange.call_args_list[3:]
        self.assertEqual([item.args[1]["method"] for item in rpc],
                         ["initialize", "notifications/initialized", "tools/list", "tools/list", "tools/call"])
        self.assertNotIn("id", rpc[1].args[1])
        for index, item in enumerate(rpc):
            headers = item.kwargs["headers"]
            self.assertTrue(headers["Authorization"] == "Bearer " + self.access)
            if index:
                self.assertTrue(headers["Mcp-Session-Id"] == self.sid)
                self.assertEqual(headers["MCP-Protocol-Version"], self.version)
        self.assertEqual(rpc[-1].args[1]["params"],
                         {"name": "get_component_detail", "arguments": {"product_code": "C00012"}})
        self.details.assert_called_once()
        payload, number, qty, instant = self.details.call_args.args
        self.assertIs(payload, self.detail)
        self.assertEqual((number, qty), ("C00012", 9))
        self.assertTrue(instant.endswith("+00:00"))
        self.assertEqual(datetime.fromisoformat(instant).isoformat(timespec="seconds"), instant)

    def test_real_normalizer_with_synthetic_text(self):
        self.details.side_effect = self.normalize
        item = dict(productCode="C00012", theRatio="20", minBuyNumber=1, minOrderQuantity=80,
                    productMinEncapsulationNumber=4000, productUnit="个", productUnsealVendition="yes",
                    productPriceList=[dict(startPurchasedNumber=30000, endPurchasedNumber=-1,
                                           productPrice="0.091")])
        self.detail["content"][0]["text"] = json.dumps(
            dict(result=dict(stockStatus="充足", productRecord=item), message=self.access))
        report = self.invoke("--authorize", rc=0)
        self.assertEqual((report["market"], report["stock_status"]), ("domestic", "充足"))
        self.assertEqual([report[k] for k in ("minBuyNumber", "minOrderQuantity", "theRatio")], [1, 80, 20])
        for key in ("available", "moq", "pack", "unit_price", "subtotal", "currency"):
            self.assertIsNone(report[key])
        self.assertIn("高量", "".join(report["warnings"]))

    def test_two_blocks_project_one_product_and_round_reel(self):
        self.details.side_effect = self.normalize
        item = dict(productCode="C00012", productUnit="个", productMinEncapsulationNumber=4000,
                    productMinEncapsulationUnit="圆盘", minBuyNumber=1, minOrderQuantity=80,
                    theRatio=20, productPriceList=[dict(startPurchasedNumber=30000,
                                                      endPurchasedNumber=-1, productPrice="0.091")])
        primary = dict(type="text", text=json.dumps(dict(result=dict(productRecord=item, stockStatus="有货"))))
        for extra in [dict(type="text", text="详情说明 " + self.client),
                      dict(type="resource_link", name="详情", uri="https://example.invalid/" + self.client)]:
            self.pages = [dict(tools=[self.spec])]
            self.detail["content"] = [primary, extra]
            report = self.invoke("--authorize", rc=0)
            self.assertEqual(report["productMinEncapsulationUnit"], "圆盘")
            self.assertIsNone(report["unit_price"])
            self.assertIsNone(report["available"])
            self.assertNotIn("content", report)

    def test_two_product_blocks_never_select_first(self):
        self.details.side_effect = self.normalize
        def block(number):
            return dict(type="text", text=json.dumps(dict(result=dict(productRecord=dict(productCode=number)))))
        for second in ("C00012", "C12"):
            self.pages = [dict(tools=[self.spec])]
            self.detail["content"] = [block("C00012"), block(second)]
            self.invoke("--authorize")

    def test_shutdown_then_join_before_close(self):
        events = []
        self.gate.shutdown.side_effect = lambda: events.append("shutdown")
        self.loop.return_value.__exit__.side_effect = lambda *args: events.append("close")
        with patch.object(api.threading, "Thread") as factory:
            factory.return_value.join.side_effect = lambda: events.append("join")
            self.invoke("--authorize", rc=0)
        self.assertEqual(events, ["shutdown", "join", "close"])

    def test_bad_metadata_never_opens_browser(self):
        for key in self.doc:
            with patch.dict(self.doc, {key: "https://example.invalid/"}):
                self.invoke("--authorize")
        self.browser.assert_not_called()
        self.loop.assert_not_called()

    def test_registration_change(self):
        for entry in [dict(scope="other"), dict(client_secret=self.access),
                      dict(redirect_uris=[]), dict(token_endpoint_auth_method="other")]:
            with patch.dict(self.registration, entry):
                self.invoke("--authorize")
        self.browser.assert_not_called()

    def test_token_not_sent_on_scope_or_type_mismatch(self):
        for entry in [dict(scope="mcp:invoke other"), dict(token_type="other"),
                      dict(access_token=self.access + "\r\n")]:
            with patch.dict(self.token, entry):
                self.invoke("--authorize")
        self.assertFalse(any(c.args[0] == "/mcp" for c in self.exchange.call_args_list))

    def test_denial_and_interrupt_close_listener(self):
        for exc in (api._Denied(), KeyboardInterrupt(), TimeoutError()):
            self.browser.side_effect = exc
            self.invoke("--authorize")
        self.assertEqual(self.loop.return_value.__exit__.call_count, 3)
        self.assertEqual(self.gate.shutdown.call_count, 3)
        self.sleep.assert_not_called()
        self.assertFalse(any(c.args[0] == "/oauth/token" for c in self.exchange.call_args_list))

    def test_timeout_after_ten_minutes(self):
        self.assertEqual(api._WAIT, 600)
        self.browser.side_effect = None
        with patch.object(api.time, "monotonic", side_effect=[0, 600]):
            self.assertIn("超时", self.invoke("--authorize")["原因"])
        self.gate.shutdown.assert_called_once()
        self.loop.return_value.__exit__.assert_called_once()

    def test_late_done_stays_available_through_mcp(self):
        def wait(event, timeout):
            if event is self.gate.ready:
                self.assertEqual(timeout, 600)
                return True
            self.assertIs(event, self.gate.displayed)
            self.assertEqual(timeout, 185)
            self.assertEqual(self.exchange.call_args.args[1]["method"], "tools/call")
            self.gate.shutdown.assert_not_called()
            return True

        with patch.object(api, "_until", side_effect=wait) as waits:
            self.invoke("--authorize", rc=0)
        self.assertEqual(waits.call_count, 2)
        self.sleep.assert_called_once_with(5)

    def test_no_token_scope_echo(self):
        del self.token["scope"]
        self.invoke("--authorize", rc=0)

    def test_interrupt_after_callback_skips_grace(self):
        def stop(_):
            self.gate.ready.set()
            raise KeyboardInterrupt()

        self.browser.side_effect = stop
        self.invoke("--authorize")
        self.sleep.assert_not_called()
        self.gate.shutdown.assert_called_once()

    def test_reject_invalid_rpc(self):
        self.mismatch = True
        self.invoke("--authorize")
        self.mismatch, self.error = False, True
        self.invoke("--authorize")
        self.error, self.version = False, "other"
        self.invoke("--authorize")
        self.details.assert_not_called()

    def test_require_checked_readonly_schema(self):
        for field, value in [
            ("name", "search"), ("annotations", {"readOnlyHint": 1}),
            ("annotations", {"readOnlyHint": True, "destructiveHint": True}),
            ("inputSchema", dict(self.spec["inputSchema"], required=["product_code", "other"])),
            ("inputSchema", dict(self.spec["inputSchema"], properties={"product_code": {"type": "array"}})),
        ]:
            self.pages = [dict(tools=[self.spec])]
            with patch.dict(self.spec, {field: value}):
                self.invoke("--authorize")
        self.assertFalse(any(c.args[0] == "/mcp" and c.args[1]["method"] == "tools/call"
                             for c in self.exchange.call_args_list))

    def test_duplicate_and_looping_pages(self):
        self.pages = [dict(tools=[self.spec, self.spec])]
        self.invoke("--authorize")
        self.pages = [dict(tools=[], nextCursor="next")] * 2
        self.invoke("--authorize")
        self.details.assert_not_called()

    def test_tool_error_and_secret_filter(self):
        self.detail["isError"] = True
        self.invoke("--authorize")
        self.details.assert_not_called()
        self.detail["isError"] = False
        self.pages = [dict(tools=[self.spec])]
        self.details.return_value["extra"] = self.access
        self.invoke("--authorize")

    def test_sensitive_error_not_repeated(self):
        self.exchange.side_effect = ValueError(self.access + self.client + self.code)
        self.invoke("--authorize")

    def test_one_callback_only(self):
        gate = self.gate
        gate.host, gate.state = "127.0.0.1:12345", secrets.token_urlsafe()
        gate.started = gate.denied = False
        gate.lock = threading.Lock()
        gate.ready, gate.displayed = threading.Event(), threading.Event()
        gate.destination, gate.code = api._ISSUER + "/oauth/authorize", None
        handler = api._Return.__new__(api._Return)
        handler.server = gate
        handler.client_address = ("127.0.0.1", 32123)
        handler.headers = Message()
        handler.headers["Host"] = gate.host
        handler._reply = lambda status, location=None: status

        def get(path):
            handler.path = path
            return handler.do_GET()

        target = "/callback?" + urlencode(dict(code=self.code, state=gate.state))
        self.assertEqual(get("/favicon.ico"), 404)
        self.assertEqual(get(target), 404)
        handler.headers["Host"] = "example.invalid"
        self.assertEqual(get("/start"), 403)
        del handler.headers["Host"]
        handler.headers["Host"] = "example.invalid"
        self.assertEqual(get("/start"), 403)
        handler.headers.replace_header("Host", gate.host)
        self.assertEqual(get("/start"), 302)
        self.assertEqual(get("/start"), 404)
        for bad in [target + "&code=x", target + "&iss=other", target + "&state=y", target + "#x",
                    target.replace(gate.state, secrets.token_urlsafe()), target + "&error=x&error=y"]:
            self.assertEqual(get(bad), 400)
            self.assertIsNone(gate.code)
        self.assertEqual(get(target), 303)
        self.assertTrue(gate.code == self.code)
        gate.code = None
        self.assertEqual(get(target), 303)
        self.assertIsNone(gate.code)
        self.assertEqual(get(target + "x"), 400)
        self.assertEqual(get("/done"), 200)
        self.assertTrue(gate.displayed.is_set())
        self.assertEqual(get("/done"), 200)

    def test_error_requires_matching_state(self):
        state = secrets.token_urlsafe()
        with self.assertRaises(api._Invalid):
            api._callback("/callback?error=denied&state=" + secrets.token_urlsafe(), state)
        with self.assertRaises(api._Denied):
            api._callback("/callback?error=denied&state=" + state, state)

    def test_concurrent_identical_callbacks_one_exchange(self):
        statuses = []
        gate = self.gate

        def dispatch(target, barrier=None):
            handler = api._Return.__new__(api._Return)
            handler.server = gate
            handler.client_address = ("127.0.0.1", 32123)
            handler.headers = Message()
            handler.headers["Host"] = gate.host
            handler._reply = lambda status, location=None: status
            handler.path = target
            if barrier:
                barrier.wait(timeout=5)
            return handler.do_GET()

        def browser(_):
            statuses.append(dispatch("/start"))
            path = "/callback?" + urlencode(dict(state=gate.state, code=self.code))
            barrier = threading.Barrier(6)
            with ThreadPoolExecutor(max_workers=6) as pool:
                jobs = [pool.submit(dispatch, path, barrier) for _ in range(6)]
                statuses.extend(job.result() for job in jobs)
            statuses.extend([dispatch(path + "&other=1"), dispatch(path + "x"),
                             dispatch(path.replace(gate.state, secrets.token_urlsafe())),
                             dispatch("/done"), dispatch("/done")])

        self.browser.side_effect = browser
        self.invoke("--authorize", rc=0)
        self.assertEqual(statuses, [302] + [303] * 6 + [400, 400, 400, 200, 200])
        self.assertIsNone(gate.code)
        self.assertEqual(sum(c.args[0] == "/oauth/token" for c in self.exchange.call_args_list), 1)
        self.details.assert_called_once()


class TransportTests(unittest.TestCase):
    def setUp(self):
        self.https = self.enterContext(patch.object(api, "HTTPSConnection"))
        self.conn = self.https.return_value
        self.r = self.conn.getresponse.return_value.__enter__.return_value
        self.r.headers.get_content_type.return_value = "application/json"
        self.r.status, self.r.length = 200, None
        self.r.getheader.return_value = None
        self.r.read.return_value = b'{"n":0.0321}'

    def test_json_decimal_and_direct_host(self):
        obj, sid = api._exchange(api._DISCOVERY)
        self.assertEqual(obj["n"], Decimal("0.0321"))
        self.assertIsNone(sid)
        self.assertEqual(self.https.call_args.args, ("passport.jlc.com",))
        self.assertTrue(self.https.call_args.kwargs["context"].check_hostname)
        self.assertEqual(self.conn.request.call_args.args[:2], ("GET", api._DISCOVERY))
        self.conn.close.assert_called_once()

    def test_token_form_and_session_headers(self):
        api._exchange("/oauth/token", {"code": secrets.token_urlsafe()})
        method, path, body, fields = self.conn.request.call_args.args
        self.assertEqual((method, path), ("POST", "/oauth/token"))
        self.assertTrue(body.startswith(b"code="))
        self.assertNotIn("Authorization", fields)
        self.assertEqual(fields["Content-Type"], "application/x-www-form-urlencoded")
        self.r.getheader.return_value = secrets.token_urlsafe() + "\n"
        with self.assertRaises(api._Invalid):
            api._exchange("/mcp", {"id": 1}, headers={})
        self.assertEqual(self.https.call_args.args, ("agent.szlcsc.com",))

    def test_redirect_denied_and_no_retry(self):
        self.r.status = 307
        with self.assertRaises(api._Invalid):
            api._exchange("/mcp", {"id": 1}, headers={})
        self.assertEqual(self.conn.request.call_count, 1)
        self.r.read.assert_not_called()
        self.conn.close.assert_called_once()

    def test_path_and_auth_isolation(self):
        for path in ("https://example.invalid", "/oauth/token", "/oauth/register"):
            with self.assertRaises(api._Invalid):
                api._exchange(path, {}, headers={"Authorization": secrets.token_urlsafe()})
        self.https.assert_not_called()

    def test_sse_skips_progress(self):
        self.r.headers.get_content_type.return_value = "text/event-stream"
        self.r.readline.side_effect = [b": ping\n", b"\n", b'data: {"jsonrpc":"2.0","method":"progress"}\n',
                                       b"\n", b'data: {"id":1,\n', b'data: "result":{}}\n', b"\n"]
        self.assertEqual(api._receive(self.r, 1), {"id": 1, "result": {}})

    def test_bad_or_oversized_json(self):
        for raw in [b'{"k":1,"k":1}', b'{"k":NaN}', b'[]', b'{}' + b' ' * api._MAX_BYTES]:
            self.r.read.return_value = raw
            with self.assertRaises(api._Invalid):
                api._receive(self.r, 1)

    def test_reject_unauthorized(self):
        self.r.status = 401
        with self.assertRaises(api._Denied):
            api._exchange("/mcp", {"id": 1}, headers={})
        self.conn.close.assert_called_once()

    def test_initialized_notifications_accept_2xx_only(self):
        note = {"method": "notifications/initialized"}
        for status in (200, 202, 204):
            self.r.status = status
            self.assertEqual(api._exchange("/mcp", note, headers={}), (None, None))
        self.r.status = 302
        with self.assertRaises(api._Invalid):
            api._exchange("/mcp", note, headers={})
        self.r.read.assert_not_called()
