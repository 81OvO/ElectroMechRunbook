"""从合成报价到严格判定与只读参考小计。不需要网络或第三方依赖。"""

from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import emr
from supply_mcp import export_rows


EXAMPLES = Path(__file__).resolve().parents[1] / "examples" / "supply"


class EstimateTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.table = Path(tmp.name) / "quotes.json"
        self.plan = Path(tmp.name) / "plan.json"
        self.quote = dict(lcsc="C900001", mpn="SYN-A", source_status="live", quoted_on="2026-03-01",
                          moq=1, pack=1, tiers_yuan=[[3, "0.003125"], [4, None]])

    def cli(self, *args, rc=0):
        out = StringIO()
        with redirect_stdout(out):
            code = emr.main(list(map(str, args)))
        result = json.loads(out.getvalue())
        self.assertEqual(code, rc, result)
        return result

    def draft(self, *rows):
        self.table.write_text(json.dumps(rows or [self.quote]), encoding="utf-8")
        self.cli("supply", "import", self.table, "--output", self.plan)

    def estimate(self, *args, rc=0):
        return self.cli("plan", self.plan, "--estimate", *args, rc=rc)

    def change(self, **kw):
        data = json.loads(self.plan.read_text(encoding="utf-8"))
        data.update(kw)
        self.plan.write_text(json.dumps(data), encoding="utf-8")

    def test_two_item_export_roundtrip_exact_yuan(self):
        item = dict(lcsc="C900001", mpn="SYN-A", quoted_on="2026-03-01", moq=1, pack=1,
                    buy_qty=3, productConsultPrice="0.003125", productDiscountPrice="0.001",
                    expireTime="2026-03-01 12:00")
        other = dict(item, lcsc="C900002", mpn="SYN-B", moq=5, pack=4, buy_qty=8, productConsultPrice="2.34")
        export_rows(self.table, dict(items=[item, other]))
        self.cli("supply", "import", self.table, "--output", self.plan)
        result = self.estimate("--sets", 3)
        self.assertEqual(result["估算套数"], 3)
        self.assertEqual(result["单套净用"], "2.343125")
        self.assertEqual(result["首批参考小计"], "18.729375")
        self.assertEqual([r["适用量"] for r in result["用料"]], [3, 8])
        self.assertEqual([r["参考单价"] for r in result["用料"]], ["0.003125", "2.34"])

    def test_unaccepted_remains_blocked_and_unchanged(self):
        self.draft()
        before = self.plan.read_bytes()
        strict = self.cli("plan", self.plan, rc=1)
        result = self.estimate("--sets", 3)
        self.assertEqual(result["原计划严格费用状态"], "未通过")
        self.assertFalse(result["放行"])
        self.assertIn("仅报价未受理，非正式放行", result["说明"])
        self.assertEqual(result["用料"][0]["供货状态"], "quote")
        self.assertNotIn("verified_order", self.plan.read_text(encoding="utf-8"))
        self.assertEqual(self.plan.read_bytes(), before)
        self.assertEqual(self.cli("plan", self.plan, rc=1), strict)

    def test_single_point_cannot_extrapolate(self):
        self.draft()
        self.assertIn("--sets", self.estimate(rc=1)["提示"])
        for n in (2, 4, 100):
            result = self.estimate("--sets", n, rc=1)
            self.assertIsNone(result["首批参考小计"])
            self.assertIn("无适用报价", str(result["用料"]))

    def test_fen_precision_and_pack(self):
        row = dict(self.quote, moq=6, pack=4, tiers=[[1, "0.000000000123"]])
        del row["tiers_yuan"]
        self.draft(row)
        result = self.estimate()
        self.assertEqual(result["单套净用"], "0.00000000000123")
        self.assertEqual(result["首批参考小计"], "0.00000000000984")
        self.assertIsNone(self.cli("plan", self.plan, rc=1)["用料"][0]["原报单价"])

    def test_original_plan_and_excluded_fees(self):
        self.cli("supply", "import", EXAMPLES / "quotes.csv", "--plan", EXAMPLES / "base.json", "--output", self.plan)
        result = self.estimate()
        self.assertFalse(result["比较草案"])
        self.assertEqual((result["单套净用"], result["首批参考小计"]), ("0.72", "2.88"))
        self.assertEqual(result["用料"][0]["需购"], 12)
        self.estimate("--sets", 3, rc=2)

    def test_invalid_sets_rejected(self):
        self.draft()
        for n in (0, -1, "3.2", 10**18):
            self.estimate("--sets", n, rc=2)
        self.estimate("--sets", 3, "--sets", 3, rc=2)
        self.cli("plan", self.plan, "--sets", 3, rc=2)

    def test_spare_and_counted_inventory(self):
        self.draft()
        data = json.loads(self.plan.read_text(encoding="utf-8"))
        data["parts"]["SYN-A"].update(spare=2, stock=[
            dict(lot="A", state="counted", process="待核", qty=4, reserved=1, loss=1),
            dict(lot="B", state="pending", process="待核", qty=10, reserved=0, loss=0)])
        self.change(boards=5, assemblies=3, parts=data["parts"])
        self.estimate("--sets", 3, rc=2)
        line, = self.estimate()["用料"]
        self.assertEqual((line["缺口"], line["需购"], line["首批参考小计"]), (3, 3, "0.009375"))

    def test_no_partial_total_when_one_price_missing(self):
        self.draft(self.quote, dict(self.quote, lcsc="C900002", mpn="SYN-B", tiers_yuan=[[1, None]]))
        result = self.estimate("--sets", 3, rc=1)
        self.assertEqual(result["用料"][0]["单套净用"], "0.003125")
        self.assertIsNone(result["单套净用"])
        self.assertIsNone(result["首批参考小计"])

    def test_expired_quote_not_used(self):
        self.draft()
        self.change(as_of="2026-03-02")
        self.assertIn("有效期", str(self.estimate("--sets", 3, rc=1)["用料"]))

    def test_known_shortage_not_used(self):
        self.draft(dict(self.quote, available=2))
        self.assertIn("不足", str(self.estimate("--sets", 3, rc=1)["用料"]))

    def test_reference_drift_rejected(self):
        self.draft()
        before = self.plan.read_text(encoding="utf-8")
        for change in (dict(unit="fen"), dict(tiers=[[3, "0.001"], [4, None]]), dict(sha256="")):
            data = json.loads(before)
            data["parts"]["SYN-A"]["offers"][0]["reference"].update(change)
            self.change(parts=data["parts"])
            self.estimate("--sets", 3, rc=2)

    def test_offer_drift_rejected(self):
        self.draft()
        before = self.plan.read_text(encoding="utf-8")
        for change in (dict(source="未核"), dict(store="国际站"), dict(state="accepted"),
                       dict(valid_until="2028-01-01"), dict(tiers=[[1, 1]]), dict(pack=3)):
            data = json.loads(before)
            data["parts"]["SYN-A"]["offers"][0].update(change)
            self.change(parts=data["parts"])
            self.estimate("--sets", 3, rc=2)

    def test_foreign_source_cannot_be_mixed(self):
        self.draft()
        self.change(source="international")
        self.estimate(rc=2)

    def test_legacy_price_needs_domestic_import(self):
        result = self.cli("plan", EXAMPLES / "base.json", "--estimate", rc=1)
        self.assertIn("重新导入", str(result["用料"]))

    def test_multi_channel_draft_skips_duplicate_row(self):
        rows = [dict(self.quote, mpn=mpn, store=store, lcsc=f"C{4000+i}",
                     source_status="snapshot", tiers_yuan=[[1, "0.1234"]])
                for i, (mpn, store) in enumerate([("DEMO-1", "立创商城"), ("DEMO-1", "嘉立创"),
                                                  ("DEMO-2", "立创商城")])]
        self.draft(*rows)
        result = self.estimate("--sets", 3)
        self.assertEqual((result["单套净用"], result["首批参考小计"]), ("0.2468", "0.7404"))
        for bom in ({"X1": "DEMO-1", "X4": "DEMO-2"}, {"X1": "DEMO-2", "X3": "DEMO-1"},
                    {"X1": "DEMO-1", "X2": "DEMO-1", "X3": "DEMO-2"}):
            self.change(bom=bom)
            self.estimate("--sets", 3, rc=2)
