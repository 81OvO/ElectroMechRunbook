"""离线入口纠错与费用边界，沿用原命令、JSON 和退出码。"""

from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import emr


EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
SUPPLY = EXAMPLES / "supply"


class OfflineHints(unittest.TestCase):
    def run_cli(self, expected, *args):
        output = StringIO()
        with redirect_stdout(output):
            code = emr.main(list(map(str, args)))
        self.assertEqual(code, expected, output.getvalue()[:240])
        return json.loads(output.getvalue())

    def search(self, *args):
        return self.run_cli(0, "supply", "suggest", *args)

    def test_empty_keyword_is_local_only(self):
        r = self.search("--query", "绿灯")
        self.assertEqual((r["total"], r["matches"], r["groups"]), (0, [], {}))
        self.assertIn("不能据此判断市场缺货", r["scope"])
        self.assertIn("--query LED", r["scope"])

    def test_keyword_recovery_retains_review(self):
        r = self.search("--query", "LED", "--limit", 1)
        self.assertTrue(r["matches"])
        self.assertNotIn("无匹配", r["scope"])
        self.assertIn("非直接替换", r["scope"])

    def test_mixed_keywords_do_not_autorelax(self):
        r = self.search("--query", "0603 DEMO-NONE")
        self.assertIn("全部命中", r["scope"])
        self.assertNotIn("DEMO-NONE", r["scope"])
        self.assertFalse(r["groups"])

    def test_code_preserves_leading_zero(self):
        r = self.search("--lcsc", "C00025804")
        self.assertFalse(r["matches"])
        self.assertIn("前导零", r["scope"])

    def test_unknown_group_explains_lookup(self):
        r = self.search("--group", "DEMO-NONE")
        self.assertIn("完整 group", r["scope"])
        self.assertNotIn("DEMO-NONE", r["scope"])

    def test_no_market_fallback(self):
        r = self.search("--market", "international", "--query", "DEMO-NONE")
        self.assertEqual(r["market"], "international")
        self.assertIn("不能推断国内", r["scope"])
        self.assertNotIn("live_argv", r["scope"])

    def test_snapshot_preserves_rounding(self):
        r = self.search("--lcsc", "C25804", "--qty", 9, "--quotes",
                        SUPPLY / "quotes.json", "--as-of", "2026-04-16")
        q = r["matches"][0]["quote"]
        self.assertEqual((q["buy"], q["amount_fen"]), (12, 288))

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "原计划.json"
        self.out = self.path.with_name("新计划.json")
        self.data = json.loads((SUPPLY / "base.json").read_bytes())
        self.part = next(iter(self.data["parts"].values()))

    def save(self):
        self.path.write_text(json.dumps(self.data, ensure_ascii=False), encoding="utf-8")

    def merge(self, expected):
        self.save()
        return self.run_cli(expected, "supply", "import", SUPPLY / "quotes.csv",
                            "--plan", self.path, "--output", self.out)

    def test_empty_offers_with_shipping_stop_before_write(self):
        self.part["offers"] = []
        reason = self.merge(2)["原因"]
        self.assertIn("先用 {}", reason)
        self.assertIn("shipping_fen", reason)
        self.assertFalse(self.out.exists())

    def test_extra_shop_never_echoed(self):
        self.data["shipping_fen"]["DEMO-UNLISTED"] = 50
        r = self.merge(2)
        self.assertIn("store", r["原因"])
        self.assertNotIn("DEMO-UNLISTED", str(r))

    def test_direct_plan_shows_same_remedy(self):
        self.part["offers"] = []
        r = self.merge(2)
        self.assertEqual(self.run_cli(2, "plan", self.path)["原因"], r["原因"])

    def test_other_validation_remains_redacted(self):
        self.data["boards"] = "DEMO-INVALID"
        r = self.merge(2)
        self.assertIn("单独运行 plan", r["原因"])
        self.assertNotIn("DEMO-INVALID", str(r))
        self.assertNotIn("shipping_fen", r["原因"])

    def test_recover_without_assuming_free_shipping(self):
        self.part["offers"] = []
        self.data["shipping_fen"] = {}
        self.merge(0)
        data = json.loads(self.out.read_bytes())
        self.assertEqual(data["shipping_fen"], {"立创商城": None})
        self.assertIsNone(self.run_cli(1, "plan", self.out)["含板合计"])

    def test_existing_shipping_kept_and_quote_still_blocked(self):
        r = self.merge(0)
        self.assertEqual(json.loads(self.out.read_bytes())["shipping_fen"], self.data["shipping_fen"])
        self.assertEqual(r["费用状态"], "未通过")
        self.assertTrue(self.run_cli(1, "plan", self.out)["阻塞"])

    def budget(self, code, *missing):
        self.data = json.loads((EXAMPLES / "delivery" / "ready.json").read_bytes())
        for key in missing:
            del self.data["limits"][key]
        self.save()
        return self.run_cli(code, "plan", self.path)

    def test_unit_pass_alone_insufficient(self):
        r = self.budget(1, "first_fen")
        self.assertEqual(r["单套净用"]["判定"], "通过")
        self.assertIn("limits.first_fen", str(r["成本提示"]))
        self.assertFalse(r["delivery"]["eligible"])

    def test_first_pass_alone_insufficient(self):
        r = self.budget(1, "unit_fen")
        self.assertEqual(r["本批首次支出"]["判定"], "通过")
        self.assertIn("limits.unit_fen", str(r["成本提示"]))
        self.assertIn("单套限额未设，仅比较", r["阻塞"])

    def test_no_caps_still_compares(self):
        r = self.budget(1, "unit_fen", "first_fen")
        self.assertEqual(r["本批首次支出"]["金额"], 21000)
        self.assertIn("limits.unit_fen", str(r["成本提示"]))
        self.assertIn("limits.first_fen", str(r["成本提示"]))

    def test_both_caps_clear_without_release(self):
        r = self.budget(0)
        self.assertNotIn("缺少 limits.", str(r["成本提示"]))
        self.assertTrue(r["delivery"]["eligible"])
        self.assertFalse(r["delivery"]["release"])

    def test_report_rejects_input_plan(self):
        page = self.path.with_suffix(".html")
        r = self.run_cli(2, "report", "--plan", SUPPLY / "base.json", "--output", page)
        self.assertIn("标准输出", r["原因"])
        self.assertFalse(page.exists())

    def test_report_keeps_blocked_result(self):
        self.merge(0)
        r = self.run_cli(1, "plan", self.out)
        raw = self.path.with_name("原报.json")
        raw.write_text(json.dumps(r, ensure_ascii=False), encoding="utf-8")
        page = raw.with_suffix(".html")
        result = self.run_cli(1, "report", "--plan", raw, "--output", page)
        self.assertEqual(result["检查结果"], "未通过")
        self.assertIn("未通过", page.read_text(encoding="utf-8"))
