"""纯离线，凭据和网络边界均在进程内替换。"""

import contextlib
from datetime import datetime
import hashlib
import io
import json
import secrets
import ssl
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import emr
import supply_live as live


class LiveTests(unittest.TestCase):
    def setUp(self):
        self.env = {k: secrets.token_hex(20) for k in ("LCSC_API_KEY", "LCSC_API_SECRET")}
        self.enterContext(patch.object(live, "getenv", self.env.get))
        self.https = self.enterContext(patch.object(live, "HTTPSConnection"))
        self.connection = self.https.return_value
        self.response = self.connection.getresponse.return_value.__enter__.return_value
        self.response.status = 200
        self.response.length = None
        self.part = dict(number="C00012", quantity=100, moq=6, order_multiple=5,
                         packaging_num=3000, isPreSale=False, prices=[
                             dict(currency="CNY", min_qty=15, max_qty=100, price=0.02341),
                             dict(currency="CNY", min_qty=5, max_qty=14, price=0.031),
                         ])
        self.data = dict(success=True, code=200, message=secrets.token_hex(20), result=self.part)
        self.marker = self.data["message"]

    def invoke(self, *args, code=0, raw=None, international=True):
        self.response.read.return_value = raw if raw is not None else json.dumps(self.data).encode()
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            market = ["--market", "international"] if international else []
            rc = emr.main(["supply", "live", *market, *(args or ["--lcsc", "C00012"])])
        for sensitive in [self.marker, *self.env.values()]:
            if sensitive:
                self.assertFalse(sensitive in out.getvalue() + err.getvalue())
        self.assertEqual(err.getvalue(), "")
        self.assertEqual(rc, code)
        return json.loads(out.getvalue())

    def domestic_stop(self, *args):
        with patch.object(live, "getenv", side_effect=AssertionError) as env, \
                patch.object(live, "_fetch", side_effect=AssertionError) as fetch:
            result = self.invoke(*args, code=2, international=False)
            env.assert_not_called()
            fetch.assert_not_called()
        self.https.assert_not_called()
        self.assertNotIn("source_status", result)
        self.assertNotIn("available", result)
        return result["原因"]

    def test_default_domestic_with_international_environment(self):
        self.assertEqual(len(self.env), 2)
        reason = self.domestic_stop()
        for expected in ("国内立创商城", "未联网", "未查价", "官方", "授权", "supply import"):
            self.assertIn(expected, reason)

    def test_explicit_domestic_offline(self):
        self.assertEqual(self.domestic_stop(), self.domestic_stop("--market", "domestic",
                         "--lcsc", "C00012", "--qty", "10"))

    def test_domestic_no_key(self):
        self.env.clear()
        reason = self.domestic_stop()
        self.assertIn("https://www.szlcsc.com/lc_agent.html", reason)
        self.assertNotIn("LCSC_API", reason)

    def test_domestic_invalid_input(self):
        for args in [("--lcsc", "C123?"), ("--lcsc", "C00012", "--qty", "0")]:
            self.assertNotIn("授权", self.domestic_stop(*args))

    def test_no_implicit_or_ambiguous_market(self):
        for options in [("--market", "inter"), ("--mar", "international"),
                        ("--market", "domestic", "--market", "international"),
                        ("--market", "international", "--market", "domestic"),
                        ("--market", "international", "--market", "international")]:
            self.domestic_stop("--lcsc", "C00012", *options)

    def test_no_credentials(self):
        self.env.clear()
        self.assertIn("supply import", self.invoke(code=2)["原因"])
        self.https.assert_not_called()

    def test_partial_credentials(self):
        for key in list(self.env):
            with self.subTest(field=key):
                before = self.env.pop(key)
                self.invoke(code=2)
                self.env[key] = before
        self.https.assert_not_called()

    def test_control_characters(self):
        self.env["LCSC_API_KEY"] += "\r\n"
        self.invoke(code=2)
        self.https.assert_not_called()

    def test_reject_invalid_numbers_before_credentials(self):
        with patch.object(live, "getenv", side_effect=AssertionError):
            for number in ["c12", "C", "C１２", "C12?x", "C12\n", "C1/C2", "C" + "1"*33]:
                self.invoke("--lcsc", number, code=2)
            for qty in ["-1", "0", "1.2", "１", "2147483648", "1_000"]:
                self.invoke("--lcsc", "C00012", "--qty", qty, code=2)
        self.https.assert_not_called()

    def test_no_abbreviation_duplicate_or_credential_option(self):
        for args in [("--lcs", "C00012"), ("--lcsc", "C00012", "--lcsc", "C00012"),
                     ("--lcsc", "C00012", "--qty", "1", "--qty", "2"),
                     ("--lcsc", "C00012", "--secret", self.env["LCSC_API_SECRET"])]:
            self.invoke(*args, code=2)
        self.https.assert_not_called()

    def test_signed_item_request(self):
        with patch.object(live.time, "time", return_value=1800000000):
            self.invoke()
        self.assertEqual(self.https.call_count, 1)
        self.assertEqual(self.https.call_args.args, ("ips.lcsc.com",))
        options = self.https.call_args.kwargs
        self.assertTrue(options["context"].check_hostname)
        self.assertEqual(options["context"].verify_mode, ssl.CERT_REQUIRED)
        self.assertGreater(options["timeout"], 0)
        self.assertEqual(self.connection.request.call_count, 1)
        method, target = self.connection.request.call_args.args
        self.assertEqual(method, "GET")
        self.assertFalse(self.env["LCSC_API_SECRET"] in target)
        uri = urlsplit(target)
        self.assertEqual(uri.path, "/rest/wmsc2agent/product/info/C00012")
        query = parse_qs(uri.query, strict_parsing=True)
        self.assertEqual(set(query), {"key", "nonce", "signature", "timestamp", "currency", "product_number"})
        self.assertEqual(query["product_number"], ["C00012"])
        self.assertEqual(query["currency"], ["CNY"])
        self.assertEqual(query["timestamp"], ["1800000000"])
        self.assertRegex(query["nonce"][0], r"^[a-zA-Z0-9]{16}$")
        key = self.env["LCSC_API_KEY"]
        self.assertTrue(query["key"] == [key])
        material = "&".join(("key=" + key, "nonce=" + query["nonce"][0],
                             "secret=" + self.env["LCSC_API_SECRET"], "timestamp=1800000000"))
        self.assertTrue(query["signature"] == [hashlib.sha1(material.encode()).hexdigest()])
        self.connection.close.assert_called_once()

    def test_stock_and_moq_multiple(self):
        result = self.invoke()
        self.assertEqual(result["lcsc"], "C00012")
        self.assertEqual(result["source_status"], "live")
        self.assertEqual(result["market"], "international")
        self.assertEqual(result["store"], "LCSC.COM")
        self.assertIn("不能用于国内", "".join(result["warnings"]))
        self.assertEqual(datetime.fromisoformat(result["queried_at"]).date().isoformat(), result["quoted_on"])
        self.assertEqual(result["stock_status"], "in_stock")
        self.assertEqual((result["requested"], result["buy_qty"], result["pack"]), (1, 10, 5))
        self.assertEqual((result["unit_price"], result["subtotal"]), ("0.031", "0.310"))

    def test_rounded_tier_exact_decimal(self):
        result = self.invoke("--lcsc", "C00012", "--qty", "11")
        self.assertEqual((result["buy_qty"], result["unit_price"], result["subtotal"]),
                         (15, "0.02341", "0.35115"))

    def test_upper_boundary(self):
        result = self.invoke("--lcsc", "C00012", "--qty", "100")
        self.assertEqual((result["shortfall"], result["subtotal"]), (0, "2.34100"))

    def test_short_after_rounding(self):
        self.part["quantity"] = 9
        result = self.invoke()
        self.assertEqual((result["stock_status"], result["shortfall"]), ("short", 1))
        self.assertIsNone(result["subtotal"])
        self.assertIn("期货", "".join(result["warnings"]))

    def test_exceeds_stock_without_presale_field(self):
        del self.part["isPreSale"]
        result = self.invoke("--lcsc", "C00012", "--qty", "101")
        self.assertIsNone(result["pre_sale"])
        self.assertEqual(result["shortfall"], 5)
        self.assertIsNone(result["unit_price"])

    def test_presale_not_confirmed(self):
        self.part["isPreSale"] = True
        result = self.invoke()
        self.assertTrue(result["pre_sale"])
        self.assertIsNone(result["subtotal"])
        self.assertIn("预售", "".join(result["warnings"]))

    def test_no_stock(self):
        self.part["quantity"] = 0
        result = self.invoke()
        self.assertEqual((result["stock_status"], result["shortfall"]), ("out", 10))
        self.assertIsNone(result["subtotal"])

    def test_missing_price(self):
        for rows in [None, [], [dict(min_qty=1, max_qty=100, currency="CNY", price=None)]]:
            self.part["prices"] = rows
            result = self.invoke()
            self.assertIsNone(result["unit_price"])
            self.assertIsNone(result["subtotal"])

    def test_no_extrapolation(self):
        for high in [None, 9]:
            self.part["prices"][1]["max_qty"] = high
            self.assertIsNone(self.invoke()["unit_price"])

    def test_invalid_tiers(self):
        for row in [dict(currency="USD"), dict(min_qty=14), dict(max_qty=13), dict(max_qty=False),
                    dict(price=-1), dict(price=0), dict(price=True), dict(price="1"), dict(price=1e-50)]:
            original = self.part["prices"][0]
            self.part["prices"][0] = {**original, **row}
            self.invoke(code=2)
            self.part["prices"][0] = original

    def test_http_permission(self):
        self.response.status = 401
        self.assertIn("拒绝", self.invoke(code=2)["原因"])
        self.response.read.assert_not_called()

    def test_http_rate_limit(self):
        self.response.status = 429
        self.assertIn("限流", self.invoke(code=2)["原因"])
        self.assertEqual(self.connection.request.call_count, 1)

    def test_redirect_no_follow(self):
        self.response.status = 307
        self.invoke(code=2)
        self.assertEqual(self.https.call_count, 1)
        self.assertEqual(self.connection.request.call_count, 1)
        self.response.read.assert_not_called()
        self.connection.close.assert_called_once()

    def test_transport_exception_contains_sensitive_text(self):
        self.connection.request.side_effect = OSError(self.marker + self.env["LCSC_API_KEY"])
        self.invoke(code=2)
        self.connection.close.assert_called_once()

    def test_timeout(self):
        self.response.read.side_effect = TimeoutError(self.marker)
        self.assertIn("超时", self.invoke(code=2)["原因"])
        self.connection.close.assert_called_once()

    def test_unknown_shape_and_malformed_json(self):
        for raw in [b"[]", b"{", b"\xff", b'{"code":200,"code":200}', b'{"message":NaN}',
                    b'[' * 2000 + b']' * 2000, b" " * (live._LIMIT + 1)]:
            self.invoke(code=2, raw=raw)
        self.response.read.assert_called_with(live._LIMIT + 1)

    def test_error_in_successful_transport(self):
        for status in [401, 429, 430, 5003, 4003, 5001, "200", True]:
            self.data["code"] = status
            self.invoke(code=2)
        self.data.update(code=200, success=1)
        self.invoke(code=2)

    def test_truncated_content_length(self):
        self.response.length = 20
        self.invoke(code=2)

    def test_unknown_price_never_falls_back_to_cheaper_tier(self):
        self.part["prices"][0]["price"] = None
        result = self.invoke("--lcsc", "C00012", "--qty", "15")
        self.assertIsNone(result["unit_price"])
        self.assertIsNone(result["subtotal"])

    def test_integer_overflow_after_rounding(self):
        self.invoke("--lcsc", "C00012", "--qty", "2147483647", code=2)

    def test_bad_product(self):
        original = self.part.copy()
        for change in [dict(number="C12"), dict(number=self.marker), dict(quantity=-1), dict(quantity=None),
                       dict(moq=False), dict(order_multiple=0), dict(isPreSale=1), dict(prices={})]:
            self.data["result"] = {**original, **change}
            self.invoke(code=2)

    def test_messages_and_free_text_not_emitted(self):
        self.part.update(description=self.marker, mpn=self.env["LCSC_API_KEY"])
        self.invoke()
