"""双版本声明和只读阶梯。所有响应均为合成数据，网络和浏览器由替身阻断。"""

from copy import deepcopy
import json
import unittest

import supply_mcp as m

if __package__:
    from . import test_supply_mcp as fake
else:
    import test_supply_mcp as fake


MODEL = "SYN-43"
LIVE = ("live", "--model", MODEL, "--authorize")
ALT = ("alternatives", "--model", MODEL, "--authorize")


def price(start, end, unit):
    return dict(startPurchasedNumber=start, endPurchasedNumber=end, productPrice=unit)


class ReadonlyTests(unittest.TestCase):
    def setUp(self):
        self.cli = cli = fake.SupplyMCP()
        self.addCleanup(cli.doCleanups)
        cli.setUp()
        self.legacy = cli.metadata.pop(m.QUOTE)
        for name in (m.DETAIL, m.BATCH, m.ALTS):
            schema = cli.metadata[name]["inputSchema"]
            del schema["required"]
            if name == m.BATCH:
                field = dict(type="array", items=dict(type="string"))
                schema["properties"].update(product_codes=field, models=deepcopy(field))
            else:
                schema["properties"]["model"] = dict(type="string")
        self.spec = cli.metadata[m.DETAIL]
        self.schema = self.spec["inputSchema"]
        for row in cli.batch["items"]:
            vo = row["productVO"] = row.pop("productRecord")
            vo.update(stockNumber=60, stockStatus=row.pop("stockStatus"), productUnit="个",
                      productPriceList=[price(1, 17, "1.2"), price(18, 29, "0.123456789123"),
                                        price(30, -1, "0.02")])
        self.item = cli.detail["productVO"]
        self.tiers = self.item["productPriceList"]

    def quote(self, *args, rc=0):
        report = self.cli.run_supply(*fake.QUOTE, *args, rc=rc)
        self.assertNotIn(m.QUOTE, [name for name, _ in self.cli.calls])
        return report

    def reject_before_call(self, reason):
        self.assertIn(reason, self.quote(rc=2)["原因"])
        self.assertEqual(self.cli.calls, [])

    def test_declared_model_cannot_hide_wrong_code_type(self):
        self.schema["properties"]["product_code"]["type"] = "integer"
        self.reject_before_call("arg_type_mismatch")

    def test_bad_model_type_even_when_query_by_code(self):
        self.schema["properties"]["model"]["type"] = "array"
        self.reject_before_call("arg_type_mismatch")

    def test_missing_model_not_a_choice(self):
        del self.schema["properties"]["model"]
        self.reject_before_call("required_missing_target")

    def test_null_required_is_not_omission(self):
        self.schema["required"] = None
        self.reject_before_call("required_missing_target")

    def test_unsatisfied_required_never_ignored(self):
        self.schema["required"] = ["product_code", "model"]
        self.reject_before_call("required_extra_fields")

    def test_readonly_hint_required(self):
        self.spec["annotations"]["readOnlyHint"] = False
        self.reject_before_call("permission_mismatch")

    def test_destructive_denied(self):
        self.spec["annotations"]["destructiveHint"] = True
        self.reject_before_call("permission_mismatch")

    def test_bad_batch_model_item(self):
        schema = self.cli.metadata[m.BATCH]["inputSchema"]
        schema["properties"]["models"]["items"]["type"] = "number"
        self.assertIn("arg_type_mismatch", self.quote("--lcsc", fake.D, rc=2)["原因"])
        self.assertEqual(self.cli.calls, [])

    def test_legacy_no_model_request(self):
        self.schema["required"] = ["product_code"]
        self.cli.run_supply(*LIVE, rc=2)
        self.assertEqual(self.cli.calls, [])

    def test_legacy_with_vo_uses_only_readonly(self):
        self.schema["required"] = ["product_code"]
        self.cli.metadata[m.QUOTE] = self.legacy
        self.assertEqual(self.quote()["quote_source"], "readonly_tiers")

    def test_no_permission_before_authorize(self):
        self.cli.stop("live", "--model", MODEL)

    def test_no_foreign_model(self):
        self.cli.stop(*LIVE, "--market", "international")

    def test_mutually_exclusive(self):
        self.cli.stop(*LIVE, "--lcsc", fake.C)
        self.cli.stop(*ALT, "--lcsc", fake.C)

    def test_invalid_models(self):
        for bad in ("", "A/B", "ABC*", "A\nB", ".abc", "A" * 97):
            self.cli.stop("live", "--authorize", "--model", bad)

    def test_duplicate_models(self):
        self.cli.stop(*LIVE, "--model", MODEL.lower())

    def test_model_is_case_sensitive(self):
        self.item["productModel"] = MODEL.lower()
        self.cli.run_supply(*LIVE, rc=2)
        self.assertEqual(self.cli.calls, [(m.DETAIL, {"model": MODEL})])

    def test_model_resolves_only_one_code(self):
        self.cli.detail["productRecord"] = dict(self.item, productCode=fake.D)
        self.cli.run_supply(*LIVE, rc=2)

    def test_model_delivery_by_resolved_code(self):
        report = self.cli.run_supply(*LIVE, "--delivery")
        self.assertEqual(self.cli.calls, [(m.DETAIL, {"model": MODEL}), (m.MATCH, {"querys": [fake.C]})])
        self.assertEqual(report["lcsc"], fake.C)
        self.assertEqual(report["deliveryDate"], "7小时内发货")

    def test_alternative_model(self):
        report = self.cli.run_supply(*ALT, "--limit", 3)
        self.assertEqual(self.cli.calls, [(m.DETAIL, {"model": MODEL}), (m.ALTS, {"model": MODEL, "limit": 3})])
        self.assertEqual(report["mpn"], MODEL)
        self.assertEqual(report["domestic"][0]["lcsc"], fake.D)

    def test_wrong_main_product(self):
        self.cli.alt["mainProductCode"] = "C0000099"
        self.cli.run_supply(*ALT, rc=2)

    def test_batch_by_model_reordered(self):
        report = self.cli.run_supply(*LIVE, "--model", "SYN-44", "--quote")
        self.assertEqual(self.cli.calls, [(m.BATCH, {"models": [MODEL, "SYN-44"]})])
        self.assertEqual([r["lcsc"] for r in report["items"]], [fake.C, fake.D])
        self.assertEqual(report["quote_source"], "readonly_tiers")

    def test_batch_by_code_reordered(self):
        report = self.quote("--lcsc", fake.D)
        self.assertEqual(self.cli.calls, [(m.BATCH, {"product_codes": [fake.C, fake.D]})])
        self.assertEqual([r["mpn"] for r in report["items"]], [MODEL, "SYN-44"])

    def test_batch_missing_model(self):
        self.cli.batch["missingModels"] = ["SYN-44"]
        self.cli.run_supply(*LIVE, "--model", "SYN-44", rc=2)

    def test_ambiguous_batch(self):
        self.cli.batch["items"][0]["productVO"]["productCode"] = fake.C
        self.cli.run_supply(*LIVE, "--model", "SYN-44", rc=2)

    def test_readonly_without_quote(self):
        row = self.cli.run_supply(*fake.LIVE, "--qty", 2)
        self.assertEqual((row["buy_qty"], row["available"], row["shortfall"]), (18, 60, 0))
        self.assertEqual(row["unit_price"], "0.123456789123")
        self.assertEqual(row["subtotal"], "2.222222204214")
        self.assertNotIn("试算摘要", row)

    def test_never_call_legacy_even_if_exposed(self):
        self.cli.metadata[m.QUOTE] = self.legacy
        report = self.quote("--qty", 25)
        self.assertEqual(self.cli.calls, [(m.DETAIL, {"product_code": fake.C})])
        self.assertEqual(report["quote_source"], "readonly_tiers")
        self.assertEqual(report["subtotal"], "0.60")
        self.assertFalse(report["试算摘要"]["放行"])
        self.assertNotIn("productConsultPrice", report)

    def test_sorted_intervals(self):
        self.tiers.reverse()
        self.assertEqual(self.quote()["tiers"][0]["startPurchasedNumber"], 1)

    def test_single_volume_never_used(self):
        self.item["productPriceList"] = [price(1000, -1, "0.01")]
        self.assertIsNone(self.cli.run_supply(*fake.LIVE)["subtotal"])
        self.quote("--qty", 1000, rc=2)

    def test_no_price_gap(self):
        self.tiers[0]["endPurchasedNumber"] = 15
        self.quote(rc=2)

    def test_no_overlap(self):
        self.tiers[1]["startPurchasedNumber"] = 17
        self.quote(rc=2)

    def test_no_missing_low_tier(self):
        self.tiers.pop(0)
        self.item["minOrderQuantity"] = 2
        self.quote("--qty", 30, rc=2)

    def test_no_zero_or_blank_price(self):
        for value in (None, 0, False, -1):
            self.tiers[1]["productPrice"] = value
            self.quote(rc=2)

    def test_hidden_never_revealed(self):
        for obj in (self.cli.detail, self.item, self.tiers[1]):
            obj["isShowPrice"] = False
            self.assertNotIn("0.123456789123", str(self.cli.run_supply(*fake.LIVE)))
            self.quote(rc=2)
            del obj["isShowPrice"]

    def test_no_tier_error(self):
        self.tiers[1]["isError"] = True
        self.quote(rc=2)

    def test_no_foreign_currency(self):
        self.item["currency"] = "USD"
        self.quote(rc=2)

    def test_no_reel_price(self):
        self.item["productUnit"] = "盘"
        self.quote(rc=2)

    def test_explicit_stock_only(self):
        del self.item["stockNumber"]
        row = self.cli.run_supply(*LIVE)
        self.assertIsNone(row["available"])
        self.assertIsNone(row["shortfall"])
        self.quote(rc=2)

    def test_negative_or_fractional_stock(self):
        for value in (-1, True, 1.1, "60+", "未知", 2**31):
            self.item["stockNumber"] = value
            self.quote(rc=2)

    def test_outer_identity_mismatch(self):
        self.cli.detail["productModel"] = "SYN-OTHER"
        self.cli.run_supply(*LIVE, rc=2)

    def test_tier_identity_mismatch(self):
        self.tiers[1]["productModel"] = "SYN-OTHER"
        self.cli.run_supply(*LIVE, rc=2)

    def test_outer_moq_mismatch(self):
        self.cli.detail["minOrderQuantity"] = 300
        self.quote(rc=2)

    def test_tier_pack_mismatch(self):
        self.tiers[1]["theRatio"] = 7
        self.quote(rc=2)

    def test_tier_stock_mismatch(self):
        self.tiers[1]["stockNumber"] = 61
        self.quote(rc=2)

    def test_disagreeing_stock(self):
        self.cli.detail["stockQuantity"] = 61
        self.quote(rc=2)

    def test_out_of_stock(self):
        self.item.update(stockNumber=0, stockStatus="无货")
        report = self.quote()
        self.assertEqual((report["available"], report["shortfall"]), (0, 18))
        self.assertIn("现货不足", str(report["warnings"]))

    def test_stock_after_round_up(self):
        self.item["stockNumber"] = "17"
        report = self.quote("--qty", 17)
        self.assertEqual(report["shortfall"], 1)

    def test_no_links_in_export(self):
        self.item.update(linkKey=self.cli.marker, pcUrl=self.cli.marker, urlSign=self.cli.marker)
        self.quote("--export", self.cli.file)
        self.cli.clean(self.cli.file.read_text(encoding="utf-8"))

    def test_no_copied_sensitive_data(self):
        self.item.update(linkKey=self.cli.marker, productModel=self.cli.marker)
        self.quote("--export", self.cli.file, rc=2)
        self.assertFalse(self.cli.file.exists())

    def test_no_nested_link_copy(self):
        self.item["productModel"] = self.cli.marker
        for key in ("linkKey", "pcUrl", "urlSign"):
            self.item[key] = {"key": self.cli.marker}
            self.quote("--export", self.cli.file, rc=2)
            self.assertFalse(self.cli.file.exists())
            del self.item[key]

    def test_no_cross_call_leak(self):
        self.item.update(linkKey=self.cli.marker)
        self.cli.alt["productVO"]["productModel"] = self.cli.marker
        self.cli.run_supply(*ALT, rc=2)

    def estimate(self, sets, *, ext=".json", rc=0):
        path = self.cli.file.with_suffix(ext)
        plan = self.cli.tmp / "plan.json"
        self.quote("--export", path)
        self.cli.clean(path.read_text(encoding="utf-8-sig"))
        self.cli.run_supply("import", path, "--output", plan)
        self.cli.cli("plan", plan, rc=1)
        return self.cli.cli("plan", plan, "--estimate", "--sets", sets, rc=rc)

    def test_json_roundtrip_changes_tier(self):
        estimate = self.estimate(25)
        self.assertEqual(estimate["首批参考小计"], "0.60")
        self.assertFalse(estimate["放行"])
        row, = json.loads(self.cli.file.read_text(encoding="utf-8"))
        self.assertEqual(row["available"], 60)
        self.assertEqual(row["tiers_yuan"], [[1, "1.2"], [18, "0.123456789123"], [30, "0.02"]])

    def test_csv_roundtrip_exact(self):
        self.assertEqual(self.estimate(3, ext=".csv")["首批参考小计"], "2.222222204214")

    def test_stock_short_blocks_estimate(self):
        self.assertIn("不足", str(self.estimate(61, rc=1)["用料"]))

    def test_finite_end_never_extrapolated(self):
        self.tiers[-1]["endPurchasedNumber"] = 32
        self.assertIn("无适用报价", str(self.estimate(33, rc=1)["用料"]))
