"""纯内存的国内工具路由与报价回灌。所有业务号、价格和标记均为合成输入。"""

from contextlib import nullcontext, redirect_stdout, redirect_stderr
from io import StringIO
import json
from pathlib import Path
import secrets
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from cost import _tier
import emr
import supply_import
import supply_live
import supply_mcp as m
import supply_oauth as oauth


C = "C000999811"
D = "C000999812"
LIVE = ("live", "--lcsc", C, "--authorize")
QUOTE = (*LIVE, "--quote")
ALT = ("alternatives", "--lcsc", C, "--authorize")
PAGE = "https://item.szlcsc.com/0000004321.html"


def block(obj):
    return {"type": "text", "text": json.dumps(obj, ensure_ascii=False)}


def spec(name, key):
    fields = {key: {"type": "string" if key == "product_code" else "array"}}
    if name == m.ALTS:
        fields["limit"] = {"type": "integer"}
    return dict(name=name, annotations=dict(readOnlyHint=name != m.QUOTE, destructiveHint=False),
                inputSchema=dict(type="object", required=[key], properties=fields))


class SupplyMCP(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(TemporaryDirectory()))
        self.file = self.tmp / "quote.json"
        self.marker = secrets.token_hex(20)
        self.access = secrets.token_hex(20)
        self.sid = secrets.token_hex(20)
        self.authorization = self.enterContext(patch.object(oauth, "_authorize", return_value=nullcontext(self.access)))
        self.browser = self.enterContext(patch.object(oauth.os, "startfile", create=True, side_effect=AssertionError))
        self.network = self.enterContext(patch.object(oauth, "HTTPSConnection", side_effect=AssertionError))
        self.env = self.enterContext(patch.object(supply_live, "getenv", side_effect=AssertionError))
        self.rpc = self.enterContext(patch.object(oauth, "_exchange", side_effect=self.reply))
        self.version = "2025-06-18"
        self.calls = []
        self.metadata = {name: spec(name, key) for name, key in [
            ("get_component_detail", "product_code"), ("get_component_details_list", "product_codes"),
            ("match_components", "querys"), ("find_alternatives", "product_code"),
            ("get_spot_pre_order_url", "spotData")]}
        self.record = dict(productCode=C, productModel="SYN-43", productGradePlateName="示例牌(ABC)",
                           smtLabel="SMT基础库", encapsulationModel="SOT-33", convesionRatio="60",
                           minOrderQuantity=17, theRatio=6)
        self.detail = dict(productRecord=self.record, stockStatus="有货", recentlySalesCount=753,
                           isHot=False, productUrl=PAGE)
        another = dict(self.detail, productRecord=dict(self.record, productCode=D, productModel="SYN-44"))
        self.batch = dict(items=[another, self.detail], missingProductCodes=[], failedProductCodes=[])
        self.match = dict(query=C, matchedBy="code", matchedProduct=dict(productCode=C,
                          channelType="self", deliveryDate="7小时内发货"))
        self.price = dict(productCode=C, productOrderNumber=18, productConsultPrice="2.3400",
                          productDiscountPrice="1.234567891234", productId=self.marker)
        self.quote = dict(quoteList=[self.price], expireTime="2034-04-10 22:31:59",
                          pcUrl=self.marker + "-url", linkKey=self.marker, urlSign=self.marker + "-sign")
        self.alt = dict(productVO=dict(self.record, productCode=D, stockStatus="充足"),
                        subLabel=["封装相同", self.marker], simScore="0.83", mainProductCode=C, productUrl=PAGE)
        self.groups = dict(domestic=[self.alt], internation=[], sameBrand=[])
        self.data = {m.DETAIL: self.detail, m.BATCH: self.batch, m.MATCH: [self.match],
                     m.QUOTE: self.quote, m.ALTS: self.groups}
        self.override = {}

    def reply(self, path, payload, *, headers):
        if path != "/mcp":
            raise AssertionError()
        method = payload["method"]
        args = payload["params"]
        if method == "notifications/initialized":
            return None, None
        if method == "initialize":
            result = dict(protocolVersion=self.version)
        elif method == "tools/list":
            result = dict(tools=list(self.metadata.values()))
        else:
            name = args["name"]
            self.calls.append((name, args["arguments"]))
            result = self.override.get(name, self.envelope(self.data[name]))
        return dict(jsonrpc="2.0", id=payload["id"], result=result), self.sid if method == "initialize" else None

    def envelope(self, result):
        return dict(content=[block(dict(code=200, ok=True, result=result)),
                             block(dict(latestSkillVersion="offline", skillPackageUrl=self.marker))])

    def clean(self, text):
        for token in (self.marker, self.access, self.sid, "pcUrl", "linkKey", "urlSign"):
            self.assertFalse(token in text)

    def cli(self, *args, rc=0):
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            status = emr.main([str(a) for a in args])
        self.clean(out.getvalue() + err.getvalue())
        self.assertEqual(err.getvalue(), "")
        for guard in (self.env, self.browser, self.network):
            guard.assert_not_called()
        self.assertEqual(status, rc, out.getvalue())
        return json.loads(out.getvalue())

    def run_supply(self, *args, rc=0):
        return self.cli("supply", *args, rc=rc)

    def stop(self, *args):
        self.run_supply(*args, rc=2)
        self.authorization.assert_not_called()
        self.rpc.assert_not_called()

    def refuse(self):
        report = self.run_supply(*QUOTE, rc=2)
        self.assertFalse(any(n == m.QUOTE for n, _ in self.calls))
        return report["原因"]

    def test_quote_needs_authorize(self):
        self.stop("live", "--lcsc", C, "--quote")

    def test_delivery_needs_authorize(self):
        self.stop("live", "--lcsc", C, "--delivery")

    def test_alts_need_authorize(self):
        self.stop("alternatives", "--lcsc", C)

    def test_overseas_rejects_quote(self):
        self.stop("live", "--market", "international", "--lcsc", C, "--quote")

    def test_overseas_rejects_double_opt_in(self):
        self.stop(*QUOTE, "--market", "international")

    def test_overseas_rejects_batch(self):
        self.stop("live", "--market", "international", "--lcsc", C, "--lcsc", D)

    def test_readonly_blocks_export(self):
        self.stop(*LIVE, "--export", self.file)

    def test_duplicate_quote(self):
        self.stop(*QUOTE, "--quote")

    def test_duplicate_delivery(self):
        self.stop(*LIVE, "--delivery", "--delivery")

    def test_duplicate_export(self):
        self.stop(*QUOTE, "--export", self.file, "--export", self.file)

    def test_no_abbreviation(self):
        self.stop(*LIVE, "--quo")

    def test_limit_low(self):
        self.stop(*ALT, "--limit", 0)

    def test_limit_high(self):
        self.stop(*ALT, "--limit", 100)

    def test_alts_no_quote(self):
        self.stop(*ALT, "--quote")

    def test_alts_no_second_target(self):
        self.stop(*ALT, "--lcsc", D)

    def test_alts_no_international(self):
        self.stop(*ALT, "--market", "international")

    def test_too_many(self):
        self.stop(*LIVE, *(x for i in range(10) for x in ("--lcsc", f"C90{i}")))

    def test_ambiguous_duplicates(self):
        self.stop(*LIVE, "--lcsc", C.replace("C000", "C"))

    def test_negotiated_version(self):
        self.run_supply(*LIVE)
        first, *rest = self.rpc.call_args_list
        self.assertEqual(first.args[1]["params"]["protocolVersion"], "2025-11-25")
        for call in rest:
            self.assertEqual(call.kwargs["headers"]["MCP-Protocol-Version"], self.version)

    def test_newer_protocol(self):
        self.version = "2025-11-25"
        self.run_supply(*QUOTE)
        self.assertEqual(self.rpc.call_args.kwargs["headers"]["MCP-Protocol-Version"], self.version)

    def test_other_version(self):
        self.version = "2024-01-10"
        self.refuse()
        self.assertEqual(self.calls, [])

    def test_missing_quote_tool(self):
        del self.metadata[m.QUOTE]
        self.refuse()
        self.assertEqual(self.calls, [])

    def test_destructive_quote(self):
        self.metadata[m.QUOTE]["annotations"]["destructiveHint"] = True
        self.refuse()

    def test_missing_destructive_hint(self):
        del self.metadata[m.QUOTE]["annotations"]["destructiveHint"]
        self.refuse()

    def test_readonly_claim_on_quote(self):
        self.metadata[m.QUOTE]["annotations"]["readOnlyHint"] = True
        self.refuse()

    def test_match_wrong_hint(self):
        self.metadata[m.MATCH]["annotations"]["readOnlyHint"] = False
        self.run_supply(*LIVE, "--delivery", rc=2)
        self.assertEqual(self.calls, [])

    def test_batch_wrong_type(self):
        self.metadata[m.BATCH]["inputSchema"]["properties"]["product_codes"]["type"] = "integer"
        self.run_supply(*LIVE, "--lcsc", D, rc=2)
        self.assertEqual(self.calls, [])

    def test_alts_wrong_limit_schema(self):
        self.metadata[m.ALTS]["inputSchema"]["properties"]["limit"]["type"] = "string"
        self.run_supply(*ALT, "--limit", 2, rc=2)
        self.assertEqual(self.calls, [])

    def test_single_readonly_details(self):
        result = self.run_supply(*LIVE)
        self.assertEqual(self.calls, [(m.DETAIL, {"product_code": C})])
        self.assertEqual(result["brand"], "示例牌(ABC)")
        self.assertEqual((result["recentlySalesCount"], result["isHot"]), (753, False))
        self.assertEqual((result["smtLabel"], result["convesionRatio"]), ("SMT基础库", 60))
        self.assertEqual(result["productUrl"], PAGE)
        self.assertIsNone(result["buy_qty"])

    def test_hot_is_boolean(self):
        self.detail["isHot"] = 1
        self.assertIsNone(self.run_supply(*LIVE)["isHot"])

    def test_sales_not_boolean(self):
        self.detail["recentlySalesCount"] = True
        self.refuse()

    def test_brand_no_path(self):
        self.record["productGradePlateName"] = "../" + self.marker
        self.assertIsNone(self.run_supply(*LIVE)["brand"])

    def test_no_cross_domain(self):
        self.detail["productUrl"] = PAGE.replace(".com", ".com.invalid")
        self.assertIsNone(self.run_supply(*LIVE)["productUrl"])

    def test_no_query_or_fragment(self):
        for suffix in ("?a=1", "#b", "/../", "\n"):
            self.detail["productUrl"] = PAGE + suffix
            self.assertIsNone(self.run_supply(*LIVE)["productUrl"])

    def test_false_success(self):
        self.override[m.DETAIL] = dict(content=[block(dict(ok=False, result=self.detail))])
        self.refuse()

    def test_ten_codes_preserve_order(self):
        codes = [f"C8880{i}" for i in range(10)]
        self.batch["items"] = [dict(self.detail, productRecord=dict(self.record, productCode=c)) for c in reversed(codes)]
        args = [s for code in codes for s in ("--lcsc", code)]
        items = self.run_supply("live", "--authorize", *args, "--qty", 41)["items"]
        self.assertEqual(self.calls, [(m.BATCH, {"product_codes": codes})])
        self.assertEqual([r["lcsc"] for r in items], codes)
        self.assertEqual({r["requested"] for r in items}, {41})

    def test_missing_products(self):
        self.batch["missingProductCodes"] = [D]
        self.run_supply(*QUOTE, "--lcsc", D, rc=2)
        self.assertEqual(len(self.calls), 1)

    def test_failed_products(self):
        self.batch["failedProductCodes"] = [D]
        self.run_supply(*QUOTE, "--lcsc", D, rc=2)
        self.assertEqual(len(self.calls), 1)

    def test_duplicate_batch_item(self):
        self.batch["items"] = [self.detail, self.detail]
        self.run_supply(*QUOTE, "--lcsc", D, rc=2)
        self.assertEqual(len(self.calls), 1)

    def test_delivery_by_code(self):
        result = self.run_supply(*LIVE, "--delivery")
        self.assertEqual(self.calls[-1], (m.MATCH, {"querys": [C]}))
        self.assertEqual((result["deliveryDate"], result["channelType"]), ("7小时内发货", "self"))

    def test_delivery_by_keyword_rejected(self):
        self.match["matchedBy"] = "keyword"
        self.run_supply(*QUOTE, "--delivery", rc=2)
        self.assertEqual(len(self.calls), 2)

    def test_delivery_code_mismatch(self):
        self.match["matchedProduct"]["productCode"] = D
        self.run_supply(*LIVE, "--delivery", rc=2)

    def test_delivery_query_mismatch(self):
        self.match["query"] = D
        self.run_supply(*LIVE, "--delivery", rc=2)

    def test_delivery_no_external_text(self):
        self.match["matchedProduct"]["deliveryDate"] = self.marker
        self.assertIsNone(self.run_supply(*LIVE, "--delivery")["deliveryDate"])

    def test_out_of_stock(self):
        self.detail["stockStatus"] = "无货"
        self.assertIn("无货", self.refuse())

    def test_unknown_stock(self):
        self.detail["stockStatus"] = self.marker
        self.refuse()

    def test_no_moq(self):
        del self.record["minOrderQuantity"]
        self.refuse()

    def test_no_ratio(self):
        del self.record["theRatio"]
        self.refuse()

    def test_not_reel_multiple(self):
        self.record["theRatio"] = 0
        self.refuse()

    def test_detail_code_mismatch(self):
        self.record["productCode"] = D
        self.assertIn("编号", self.refuse())

    def test_round_up_overflow(self):
        self.run_supply(*QUOTE, "--qty", 2147483647, rc=2)
        self.assertEqual(len(self.calls), 1)

    def test_moq_off_multiple(self):
        result = self.run_supply(*QUOTE)
        self.assertEqual(result["buy_qty"], 18)
        self.assertEqual(self.calls[-1], (m.QUOTE, dict(spotData=[dict(productCode=C, purchaseNumber=18)])))

    def test_round_up_from_demand(self):
        self.price["productOrderNumber"] = 30
        result = self.run_supply(*QUOTE, "--qty", 25)
        self.assertEqual(result["buy_qty"], 30)

    def test_batch_price_by_exact_code(self):
        self.quote["quoteList"].insert(0, dict(self.price, productCode=D, productConsultPrice="4.25"))
        items = self.run_supply(*QUOTE, "--lcsc", D)["items"]
        self.assertEqual([r["subtotal"] for r in items], ["42.1200", "76.50"])

    def test_decimal_subtotals(self):
        result = self.run_supply(*QUOTE)
        self.assertEqual(result["consult_subtotal"], "42.1200")
        self.assertEqual(result["discount_subtotal"], "22.222222042212")
        self.assertEqual(result["expireTime"], self.quote["expireTime"])
        self.assertIn("不含全单运费与板费", str(result["warnings"]))

    def test_no_discount(self):
        del self.price["productDiscountPrice"]
        self.assertIsNone(self.run_supply(*QUOTE)["discount_subtotal"])

    def test_price_quantity_mismatch(self):
        self.price["productOrderNumber"] = 17
        self.assertIn("数量", self.run_supply(*QUOTE, rc=2)["原因"])

    def test_price_code_mismatch(self):
        self.price["productCode"] = D
        self.run_supply(*QUOTE, rc=2)

    def test_extra_price(self):
        self.quote["quoteList"].append(dict(self.price, productCode=D))
        self.run_supply(*QUOTE, rc=2)

    def test_nonpositive_price(self):
        self.price["productConsultPrice"] = "0"
        self.run_supply(*QUOTE, rc=2)

    def test_bool_discount(self):
        self.price["productDiscountPrice"] = False
        self.run_supply(*QUOTE, rc=2)

    def test_reject_price_injection(self):
        self.price["productConsultPrice"] = self.marker
        self.run_supply(*QUOTE, rc=2)

    def test_reject_expiry_injection(self):
        self.quote["expireTime"] = self.marker
        self.run_supply(*QUOTE, rc=2)

    def test_402_only_repeat_multiple(self):
        self.override[m.QUOTE] = dict(isError=True, content=[block(dict(code=402, ok=False,
            message="商品" + C + "必须以23的倍数购买" + self.marker))])
        why = self.run_supply(*QUOTE, rc=2)["原因"]
        self.assertIn("402", why)
        self.assertIn("23", why)

    def test_402_no_message(self):
        self.override[m.QUOTE] = dict(isError=True, content=[block(dict(code=402))])
        self.assertIn("倍数", self.run_supply(*QUOTE, rc=2)["原因"])

    def test_untrusted_success(self):
        self.override[m.QUOTE] = dict(content=[block(dict(code=200, ok=False, result=self.quote))])
        self.run_supply(*QUOTE, rc=2)

    def test_is_error_overrides_price(self):
        self.override[m.QUOTE] = dict(self.envelope(self.quote), isError=True)
        self.run_supply(*QUOTE, rc=2)

    def test_conflicting_block(self):
        self.override[m.QUOTE] = dict(content=[block(dict(code=200, ok=True, result=self.quote))] * 2)
        self.run_supply(*QUOTE, rc=2)

    def test_mirror_detail(self):
        self.record["productModel"] = self.marker
        self.run_supply(*QUOTE, rc=2)

    def test_mirror_price(self):
        self.quote["linkKey"] = self.price["productConsultPrice"]
        self.run_supply(*QUOTE, rc=2)

    def test_wire_projection(self):
        data = dict(jsonrpc="2.0", id=4, result=self.envelope(self.quote))
        clean = oauth._decode(json.dumps(data).encode(), quote=True)
        self.clean(json.dumps(clean))
        self.assertEqual(clean["result"][C]["productConsultPrice"], "2.3400")

    def test_malformed_no_chain(self):
        with self.assertRaises(m.Rejected) as exc:
            m.parse_quote(dict(content=[{"text": "{" + self.marker}]))
        self.assertIsNone(exc.exception.__context__)
        self.clean(str(exc.exception))

    def test_transport_error_sanitized(self):
        self.rpc.side_effect = OSError(self.marker)
        with self.assertRaises(ValueError) as exc:
            oauth.lookup(C, 9, quote=True)
        self.assertIsNone(exc.exception.__context__)
        self.clean(str(exc.exception))

    def test_alternatives_groups(self):
        self.groups["sameBrand"].append(self.alt)
        result = self.run_supply(*ALT)
        self.assertEqual(self.calls, [(m.ALTS, {"product_code": C})])
        self.assertEqual(result["internation"], [])
        self.assertEqual(result["sameBrand"], result["domestic"])
        candidate, = result["domestic"]
        self.assertEqual((candidate["lcsc"], candidate["brand"], candidate["subLabel"]),
                         (D, "示例牌(ABC)", ["封装相同"]))
        self.assertEqual((candidate["moq"], candidate["pack"], candidate["simScore"]), (17, 6, "0.83"))
        self.assertIn("引脚/额定值/保护", str(result["warnings"]))

    def test_explicit_limit(self):
        self.run_supply(*ALT, "--limit", 99)
        self.assertEqual(self.calls[0][1], {"limit": 99, "product_code": C})

    def test_alternative_target_mismatch(self):
        self.alt["mainProductCode"] = D
        self.run_supply(*ALT, rc=2)

    def test_export_refuse_existing(self):
        self.file.write_bytes(b"saved")
        self.stop(*QUOTE, "--export", self.file)
        self.assertEqual(self.file.read_bytes(), b"saved")

    def test_export_bad_paths(self):
        for name in ("NUL.csv", "a:stream:bad.json", "a.tsv", "a.json:more.csv"):
            self.stop(*QUOTE, "--export", self.tmp / name)

    def test_export_reject_late_collision(self):
        target = m.export_target(str(self.file))
        self.file.write_bytes(b"new")
        with self.assertRaises(ValueError):
            m.export_rows(target, self.run_supply(*QUOTE))
        self.assertEqual(self.file.read_bytes(), b"new")

    def test_export_failure_leaves_no_temp(self):
        self.price["productCode"] = D
        self.run_supply(*QUOTE, "--export", self.file, rc=2)
        self.assertEqual(list(self.tmp.iterdir()), [])

    def test_export_missing_model(self):
        del self.record["productModel"]
        self.run_supply(*QUOTE, "--export", self.file, rc=2)
        self.assertFalse(self.file.exists())

    def round_trip(self, path):
        result = self.run_supply(*QUOTE, "--export", path)
        self.clean(path.read_text(encoding="utf-8-sig"))
        plan = self.tmp / "plan.json"
        imported = self.run_supply("import", path, "--output", plan)
        row, = imported["quotes"]
        self.assertEqual(row["source_status"], "live")
        self.assertEqual(row["quoted_on"], result["quoted_on"])
        self.assertEqual(row["state"], "quote")
        self.assertIsNone(row["available"])
        line, = self.cli("plan", plan, rc=1)["用料"]
        self.assertIn("仅报价", line["受阻"])
        self.assertIsNone(line["单价"])
        self.assertEqual(line["原报单价"], 234)
        self.clean(plan.read_text(encoding="utf-8"))
        self.assertEqual(set(self.tmp.iterdir()), {path, plan})

    def test_export_json(self):
        self.round_trip(self.file)

    def test_export_csv(self):
        self.round_trip(self.file.with_suffix(".csv"))

    def test_cannot_upgrade(self):
        self.run_supply(*QUOTE, "--export", self.file)
        self.run_supply("import", self.file, "--source-status", "verified_order",
                        "--output", self.tmp / "plan.json", rc=2)

    def test_snapshot_exact_quantity_only(self):
        self.price["productOrderNumber"] = 30
        self.run_supply(*QUOTE, "--qty", 29, "--export", self.file)
        row, = supply_import.read_quotes(self.file)
        for qty, value in ((24, None), (30, 234), (36, None)):
            self.assertEqual(_tier(row["tiers"], qty, "SYN")[1], value)

    def test_snapshot_fractional_fen(self):
        self.price["productConsultPrice"] = "0.123456"
        self.run_supply(*QUOTE, "--export", self.file)
        row, = supply_import.read_quotes(self.file)
        self.assertEqual(row["original_tiers"][0], [18, "0.123456"])
        self.assertIsNone(row["tiers"][0][1])


    def test_reject_unc_before_filesystem(self):
        with patch.object(Path, "is_dir") as probe:
            for prefix in ("//", "\\\\", "\\/", "/\\"):
                self.stop(*QUOTE, "--export", prefix + "offline.invalid/share/out.json")
            probe.assert_not_called()

    def test_reject_windows_devices_before_filesystem(self):
        with patch.object(Path, "is_dir") as probe:
            for name in ("PRN.json", "COM3.a.csv", "Lpt1 .csv", "conout$.json", "out.txt:s.csv"):
                self.stop(*QUOTE, "--export", name)
            probe.assert_not_called()

    def test_business_return_whitelist(self):
        quoted = m._business(self.envelope(self.quote), quote=True)
        self.clean(json.dumps(quoted))
        self.assertEqual(set(quoted[C]), {"productOrderNumber", "productConsultPrice",
                                          "productDiscountPrice", "expireTime"})

    def test_business_malformed_no_raw(self):
        with self.assertRaises(m.Rejected) as caught:
            m._business(dict(content=[{"text": self.marker + "{"}]), quote=True)
        self.clean(str(caught.exception))
        self.assertIsNone(caught.exception.__context__)

    def test_receive_quote_json(self):
        response = Mock(length=0)
        response.headers.get_content_type.return_value = "application/json"
        response.read.return_value = json.dumps(dict(jsonrpc="2.0", id=3, result=self.envelope(self.quote))).encode()
        received = oauth._receive(response, 3, quote=True)
        self.clean(json.dumps(received))
        self.assertEqual(received["result"][C]["productOrderNumber"], 18)

    def test_receive_quote_event_stream(self):
        response = Mock()
        response.headers.get_content_type.return_value = "text/event-stream"
        wire = json.dumps(dict(jsonrpc="2.0", id=4, result=self.envelope(self.quote))).encode()
        response.readline.side_effect = [b'data: {"jsonrpc":"2.0","method":"notice"}\n', b"\n",
                                         b"data: " + wire + b"\n", b"\n"]
        received = oauth._receive(response, 4, quote=True)
        self.clean(json.dumps(received))
        self.assertEqual(received["result"][C]["productConsultPrice"], "2.3400")

    def test_decode_broken_json(self):
        with self.assertRaises(oauth._Invalid) as caught:
            oauth._decode(("{" + self.marker).encode(), quote=True)
        self.clean(str(caught.exception))
        self.assertIsNone(caught.exception.__context__)

    def test_402_alias_in_multiple(self):
        message = "必须以517的倍数购买"
        self.override[m.QUOTE] = dict(isError=True, content=[block(dict(code=402, msg=message, linkKey="517"))])
        why = self.run_supply(*QUOTE, rc=2)["原因"]
        self.assertNotIn("517", why)

    def test_batch_import_distinct_models(self):
        self.quote["quoteList"].append(dict(self.price, productCode=D))
        self.run_supply(*QUOTE, "--lcsc", D, "--export", self.file)
        result = self.run_supply("import", self.file, "--output", self.tmp / "plan.json")
        self.assertEqual([row["lcsc"] for row in result["quotes"]], [C, D])

    def test_batch_ambiguous_model_refuses_export(self):
        self.batch["items"][0]["productRecord"]["productModel"] = self.record["productModel"]
        self.quote["quoteList"].append(dict(self.price, productCode=D))
        self.run_supply(*QUOTE, "--lcsc", D, "--export", self.file, rc=2)
        self.assertFalse(self.file.exists())


