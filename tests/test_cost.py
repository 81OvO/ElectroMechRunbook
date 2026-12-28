"""费用边界、命令行及对账契约，运行时不需要 EDA 或网络。"""

from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from cost import estimate
from emr import main


ROOT = Path(__file__).resolve().parents[1]
READY = ROOT / "examples" / "ready.json"


def read_example():
    return json.loads(READY.read_text(encoding="utf-8"))


def run_cli(*args):
    stream = StringIO()
    with redirect_stdout(stream):
        status = main(list(args))
    return status, json.loads(stream.getvalue())


class CostTests(unittest.TestCase):
    def setUp(self):
        self.plan = read_example()

    def test_public_examples(self):
        for case, code, state, unit, first in (
            ("ready", 0, "通过", 421, 2057),
            ("pack_over", 1, "超限", 421, 2567),
            ("zero_delta", 1, "超限", 501, 2297),
            ("missing_price", 1, "待核", None, None),
        ):
            with self.subTest(case=case):
                proc = subprocess.run(
                    [sys.executable, "-B", "emr.py", "plan", f"examples/{case}.json"],
                    cwd=ROOT, capture_output=True, encoding="utf-8", timeout=15,
                )
                self.assertEqual(proc.returncode, code, proc.stderr)
                report = json.loads(proc.stdout)
                self.assertEqual(report["费用状态"], state)
                self.assertIsNone(report["板图对账"])
                self.assertEqual(report["单套净用"]["金额"], unit)
                self.assertEqual(report["本批首次支出"]["金额"], first)
                if case == "zero_delta":
                    for name in ("单套净用", "本批首次支出"):
                        self.assertEqual(report[name]["相对基线增量"], 0)
                    self.assertEqual(report["单套净用"]["余量"], -31)
                if case == "missing_price":
                    self.assertEqual(report["单套净用"]["已知小计"], 146)
                    self.assertEqual(report["本批首次支出"]["已知小计"], 1232)
                    self.assertIsNone(report["本批首次支出"]["余量"])
                    self.assertIsNone(report["含板合计"])

    def test_group_before_rounding_and_charge_shipping_once(self):
        report = estimate(self.plan)
        rows = {row["料号"]: row for row in report["用料"]}
        row = rows["DEMO-R"]
        self.assertEqual(row["位号"], ["R1", "R2"])
        self.assertEqual([row[k] for k in ("本批需用", "取用库存", "缺口", "需购", "新购余料")],
                         [8, 4, 4, 6, 2])
        self.assertEqual([row["单价"], row["单套净用"], row["货款"]], [11, 22, 66])
        self.assertEqual(report["分店"]["甲店"]["货款"], 891)
        self.assertEqual(report["分店"]["乙店"]["货款"], 496)
        self.assertEqual(report["运费合计"], 260)
        self.assertEqual(report["含板合计"], 2407)
        self.assertEqual(report["单套净用"]["余量"], 49)
        self.assertEqual(report["本批首次支出"]["余量"], 293)

    def test_board_and_external_use_same_code(self):
        self.plan["extras"]["DEMO-R"] = 1
        row = next(r for r in estimate(self.plan)["用料"] if r["料号"] == "DEMO-R")
        self.assertEqual([row["本批需用"], row["缺口"], row["需购"], row["货款"]], [12, 8, 9, 99])

    def test_in_stock_requires_value_but_no_orders(self):
        for offer in self.plan["offers"].values():
            offer.update(stock=20, available=None)
        self.plan["shipping_fen"] = {}
        report = estimate(self.plan)
        self.assertEqual(report["单套净用"]["金额"], 421)
        self.assertEqual(report["本批首次支出"]["金额"], 410)
        self.assertEqual(report["分店"], {})
        self.plan["offers"]["DEMO-U"]["tiers"] = [[1, None]]
        report = estimate(self.plan)
        self.assertEqual(report["费用状态"], "待核")
        self.assertIsNone(report["单套净用"]["金额"])
        self.assertEqual(report["本批首次支出"]["金额"], 410)

    def test_supply_covers_packs_not_just_gap(self):
        for qty in (None, 5):
            with self.subTest(qty=qty):
                self.plan["offers"]["DEMO-R"]["available"] = qty
                report = estimate(self.plan)
                self.assertEqual(report["费用状态"], "待核")
                self.assertIsNone(report["本批首次支出"]["金额"])
                self.assertIn("DEMO-R", report["待核"][0])

    def test_unknown_fees_not_free(self):
        for key in ("shipping_fen", "assembly_fen", "board_fen"):
            with self.subTest(key=key):
                plan = read_example()
                if key == "shipping_fen":
                    del plan[key]["乙店"]
                else:
                    plan[key] = None
                report = estimate(plan)
                self.assertEqual(report["费用状态"], "待核")
                self.assertIsNone(report["含板合计"])
        self.plan["board_fen"] = 0
        self.assertEqual(estimate(self.plan)["本批首次支出"]["金额"], 2057)

    def test_no_default_limits_and_exact_equality(self):
        del self.plan["limits"]
        report = estimate(self.plan)
        self.assertEqual(report["费用状态"], "待核")
        self.assertIsNone(report["单套净用"]["限额"])
        self.assertIsNone(report["本批首次支出"]["余量"])
        self.plan["limits"] = None
        self.assertEqual(estimate(self.plan), report)
        self.plan["limits"] = {"unit_fen": 421, "first_fen": 2057}
        self.assertEqual(estimate(self.plan)["费用状态"], "通过")

    def test_plan_rejects_grouped_references_and_preserves_zeros(self):
        bom = self.plan["bom"]
        del bom["R2"]
        for group in ("R1,R2", "R1 R2", "R1–R2", "R1、R2", "R1R2"):
            with self.subTest(group=group), self.assertRaises(ValueError):
                estimate({**self.plan, "bom": {"U1": "DEMO-U", "J1": "DEMO-J", group: "DEMO-R"}})
        bom["R02"] = "DEMO-R"
        row = next(r for r in estimate(self.plan)["用料"] if r["料号"] == "DEMO-R")
        self.assertEqual(row["位号"], ["R02", "R1"])

    def test_known_subtotal_alone_can_exceed_limit(self):
        self.plan["offers"]["DEMO-J"]["tiers"] = [[1, None]]
        self.plan["limits"]["unit_fen"] = 300
        report = estimate(self.plan)
        self.assertEqual(report["单套净用"]["判定"], "超限")
        self.assertIsNone(report["单套净用"]["金额"])
        self.assertTrue(report["待核"])

    def test_reject_bad_shape_and_unsupported_inputs(self):
        for field, value in (
            ("boards", True), ("assemblies", 10), ("as_of", "2025-02-29"),
            ("bom", {"R1": "DNP"}), ("offers", {}), ("board_fen", -1),
            ("assembly_fen", 2.5), ("dnp", ["R2"]), ("expires", "2026-01-01"),
        ):
            with self.subTest(field=field), self.assertRaises(ValueError):
                estimate({**self.plan, field: value})
        for key, value in (("reserved", 6), ("pack", 0), ("available", -1),
                           ("tiers", [[7, 15]]), ("tiers", [[5, 15], [1, 10]]),
                           ("tiers", [[1, 0]]), ("tiers", [[1, 0.6]]), ("tiers", [[1, True]])):
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                plan = read_example()
                plan["offers"]["DEMO-R"][key] = value
                estimate(plan)

    def test_cli_rejects_duplicate_keys_and_malformed_numbers(self):
        for raw in ('{"R1":"A","R1":"B"}', '{"fee":NaN}', '{"fee":1.5}', '{'):
            with self.subTest(raw=raw), patch.object(Path, "read_text", return_value=raw):
                code, out = run_cli("plan", "case.json")
                self.assertEqual(code, 2)
                self.assertIn("原因", out)
        self.assertEqual(run_cli("check", str(READY))[0], 2)


class ReconcileTests(unittest.TestCase):
    def setUp(self):
        self.parts = read_example()["bom"]
        self.evidence = {"parts": self.parts, "sha256": "a" * 64, "cli_version": "demo"}
        self.reader = Mock(return_value=self.evidence)
        adapter = SimpleNamespace(read_board=self.reader)
        context = patch.dict(sys.modules, {"eda": adapter})
        context.start()
        self.addCleanup(context.stop)

    def check(self, case="ready"):
        return run_cli("check", str(READY.with_name(f"{case}.json")),
                       "--pcb", "piece.epcb2", "--cli", "demo-cli")

    def test_success_requires_board_but_not_external_parts(self):
        code, out = self.check()
        self.reader.assert_called_once_with(Path("piece.epcb2"), "demo-cli")
        self.assertEqual(code, 0)
        self.assertEqual(out["板图对账"]["差异"], [])
        self.assertEqual(out["板图对账"]["板图SHA256"], "a" * 64)

    def test_full_codes_extra_and_missing_references(self):
        self.parts["U1"] += "-ALT"
        del self.parts["R2"]
        self.parts["X1"] = "DEMO-CORD"
        code, out = self.check()
        self.assertEqual(code, 1)
        diffs = out["板图对账"]["差异"]
        self.assertEqual({d["位号"]: d["问题"] for d in diffs},
                         {"R2": "板上缺少", "U1": "料号不同", "X1": "板上多出"})

    def test_good_board_does_not_override_cost(self):
        code, out = self.check("zero_delta")
        self.assertEqual(code, 1)
        self.assertEqual(out["板图对账"]["判定"], "通过")
        self.assertEqual(out["费用状态"], "超限")

    def test_tool_or_evidence_failure(self):
        self.evidence["sha256"] = ""
        self.assertEqual(self.check()[0], 2)
        self.reader.side_effect = ValueError("示例工具拒绝输入")
        code, out = self.check()
        self.assertEqual(code, 2)
        self.assertIn("拒绝", out["原因"])


if __name__ == "__main__":
    unittest.main()
