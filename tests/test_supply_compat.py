"""国内响应形态与拒收边界。仅合成内存数据，沿用阻断浏览器和网络的命令行替身。"""

import json
import unittest

from supply_detail import normalize
import supply_mcp as mcp

if __package__:
    from . import test_supply_mcp as fake
else:
    import test_supply_mcp as fake


AT = "2031-08-16T00:00:00+00:00"
C, D = fake.C, fake.D


def payload(**fields):
    return dict(content=[fake.block(fields)])


class DetailCompatibility(unittest.TestCase):
    def setUp(self):
        self.item = dict(productCode=C, code=None, productModel="DEMO-445")
        self.result = dict(productRecord=self.item, stockStatus="有货",
                           productCouponList=[dict(productCode=D, productModel="NOT-THE-ITEM")])

    def read(self, **fields):
        return normalize(payload(result=self.result, **fields), C, 3, AT)

    def test_coupon_never_supplies_identity(self):
        self.assertEqual(self.read()["mpn"], "DEMO-445")
        self.item["productCode"] = D
        self.result["productCouponList"][0]["productCode"] = C
        with self.assertRaises(ValueError):
            self.read()

    def test_same_code_price_and_activity_references(self):
        self.item["productPriceList"] = [dict(productCode=C, productPrice="2.10",
                                              startPurchasedNumber=1, endPurchasedNumber=-1)]
        self.result["productActivityList"] = [dict(productCode=C)]
        self.assertEqual(self.read()["tiers"][0]["productPrice"], "2.10")
        self.item["productPriceList"][0]["productCode"] = D
        with self.assertRaises(ValueError):
            self.read()

    def test_accepted_statuses(self):
        for code in (None, 0, "0", 200, "200"):
            self.item["code"] = code
            self.assertEqual(self.read()["lcsc"], C)

    def test_bad_statuses(self):
        for code in (False, 400, "401", "fail", [], {}, 0.0):
            self.item["code"] = code
            with self.subTest(code=code), self.assertRaises(ValueError):
                self.read()

    def test_null_does_not_cancel_failures(self):
        for change in (dict(ok=False), dict(isError=True), dict(success=False), dict(errorCode=503)):
            self.result["productRecord"] = dict(self.item, **change)
            with self.assertRaises(ValueError):
                self.read()

    def test_envelope_conflicts(self):
        for change in (dict(productRecord=self.item), dict(stockStatus="无货"),
                       dict(productCode=C), dict(productRecordList=[])):
            with self.assertRaises(ValueError):
                self.read(**change)
            with self.assertRaises(ValueError):
                normalize(dict(payload(result=self.result), **change), C, 3, AT)

    def test_other_subjects_under_result(self):
        for change in (dict(productCode=C), dict(productRecordList=[]), dict(items=[dict(productCode=D)]),
                       dict(other=dict(productRecord=self.item)), dict(productCouponList=dict(productCode=D))):
            with self.assertRaises(ValueError):
                normalize(payload(result=dict(self.result, **change)), C, 3, AT)

    def test_coupon_cannot_hide_conflicts(self):
        for key in ("productRecord", "productRecordList", "stockStatus", "productPriceList", "productCode"):
            self.result["productCouponList"][0]["more"] = [{key: D}]
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.read()

    def test_record_cannot_hide_another_record(self):
        self.item["extra"] = {"productRecord": {"productCode": C}}
        with self.assertRaises(ValueError):
            self.read()

    def test_repeated_blocks(self):
        body = payload(result=self.result)
        body["content"] *= 2
        with self.assertRaises(ValueError):
            normalize(body, C, 3, AT)


class GroupCompatibility(unittest.TestCase):
    def parse(self, result):
        return mcp.alternatives(payload(result=result), C, AT)

    def test_result_missing(self):
        with self.assertRaisesRegex(mcp.Rejected, "缺少 result"):
            mcp.alternatives(payload(ok=True), C, AT)

    def test_result_type(self):
        for value in (None, [], 0, "domestic"):
            with self.assertRaisesRegex(mcp.Rejected, "分组对象"):
                self.parse(value)

    def test_absent_groups(self):
        with self.assertRaisesRegex(mcp.Rejected, "缺少分组"):
            self.parse({})

    def test_explicit_empty_group(self):
        for value in (None, []):
            report = self.parse(dict(internation=value))
            self.assertEqual([report[k] for k in ("domestic", "internation", "sameBrand")], [[], [], []])

    def test_unknown_key_not_echoed(self):
        with self.assertRaisesRegex(mcp.Rejected, "未知分组") as exc:
            self.parse({"domestic": [], "NEVER-ECHO": None})
        self.assertNotIn("NEVER-ECHO", str(exc.exception))

    def test_falsey_groups_are_not_null(self):
        for value in ("", {}, False, 0):
            with self.assertRaisesRegex(mcp.Rejected, "列表"):
                self.parse(dict(sameBrand=value))

    def test_malformed_candidate_not_skipped(self):
        for value in (None, {}, dict(productVO=[]), dict(productVO=dict(productCode=D), mainProductCode=C),
                      dict(productVO=dict(productCode=D), mainProductCode=C, simScore="bad")):
            with self.assertRaisesRegex(mcp.Rejected, "候选"):
                self.parse(dict(domestic=[value]))


class OfflineRoute(unittest.TestCase):
    def setUp(self):
        self.cli = fake.SupplyMCP()
        self.addCleanup(self.cli.doCleanups)
        self.cli.setUp()

    def test_batch_delivery_quote_export_clean(self):
        cli = self.cli
        for row in cli.batch["items"]:
            row["productRecord"]["code"] = None
            row["productCouponList"] = [dict(productCode=D, urlSign=cli.marker, pcUrl=cli.marker, linkKey=cli.marker)]
        cli.data[mcp.MATCH].append(dict(cli.match, query=D, matchedProduct=dict(cli.match["matchedProduct"], productCode=D)))
        cli.quote["quoteList"].append(dict(cli.price, productCode=D))
        report = cli.run_supply(*fake.QUOTE, "--lcsc", D, "--qty", 3, "--delivery", "--export", cli.file)
        self.assertEqual([row["buy_qty"] for row in report["items"]], [18, 18])
        lines = report["试算摘要"]["明细"]
        self.assertEqual([row["lcsc"] for row in lines], [C, D])
        self.assertEqual([row["适用量"] for row in lines], [18, 18])
        self.assertEqual([row["发货时效"] for row in lines], ["7小时内发货"] * 2)
        data = cli.file.read_text(encoding="utf-8")
        cli.clean(data)
        self.assertNotIn("试算摘要", data)
        self.assertEqual([r["state"] for r in json.loads(data)], ["quote", "quote"])

    def test_summary_precedes_detail_and_preserves_precision(self):
        report = self.cli.run_supply(*fake.QUOTE, "--qty", 3, "--delivery")
        self.assertEqual(next(iter(report)), "试算摘要")
        summary = report["试算摘要"]
        self.assertEqual(summary["币种"], "CNY")
        self.assertIs(summary["放行"], False)
        self.assertIn("仅报价未受理，非正式放行", summary["说明"])
        line, = summary["明细"]
        self.assertEqual(line, dict(lcsc=C, SMT库别="SMT基础库", 近期销量=753, 热门=False,
                                    发货时效="7小时内发货", 需求量=3, 起订量=17, 购买倍数=6, 适用量=18,
                                    原价单价="2.3400", 原价小计="42.1200",
                                    折扣单价="1.234567891234", 折扣小计="22.222222042212"))

    def test_summary_keeps_unknowns(self):
        del self.cli.price["productDiscountPrice"]
        del self.cli.detail["isHot"], self.cli.detail["recentlySalesCount"], self.cli.record["smtLabel"]
        line, = self.cli.run_supply(*fake.QUOTE)["试算摘要"]["明细"]
        for key in ("折扣单价", "折扣小计", "SMT库别", "近期销量", "热门", "发货时效"):
            self.assertIsNone(line[key])

    def test_no_summary_without_valid_quote(self):
        self.assertNotIn("试算摘要", self.cli.run_supply(*fake.LIVE, "--delivery"))
        self.cli.price["productOrderNumber"] = 1
        self.assertNotIn("试算摘要", self.cli.run_supply(*fake.QUOTE, rc=2))

    def test_batch_parallel_subject_rejected(self):
        self.cli.batch["productRecordList"] = []
        self.cli.run_supply(*fake.QUOTE, "--lcsc", D, rc=2)
        self.assertEqual([call[0] for call in self.cli.calls], [mcp.BATCH])

    def test_limited_candidates_clean(self):
        cli = self.cli
        cli.alt.update(linkKey=cli.marker, pcUrl=cli.marker, urlSign=cli.marker)
        cli.data[mcp.ALTS] = dict(domestic=None, sameBrand=[cli.alt])
        report = cli.run_supply(*fake.ALT, "--limit", 5)
        self.assertEqual(report["sameBrand"][0]["lcsc"], D)
        self.assertEqual(report["internation"], [])
        self.assertIn("引脚/额定值/保护", str(report["warnings"]))

    def test_duplicated_sensitive_value_rejected(self):
        cli = self.cli
        cli.record["productModel"] = cli.marker
        for key in ("pcUrl", "linkKey", "urlSign"):
            cli.detail["productCouponList"] = [dict(productCode=C, **{key: cli.marker})]
            cli.refuse()
