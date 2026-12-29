"""核价、供货和工程约束的离线对照。全部金额为合成的人民币分。"""

from copy import deepcopy
import json
from pathlib import Path
import unittest

from planner import evaluate


CASES = Path(__file__).resolve().parents[1] / "examples" / "plans"


def load(name):
    return json.loads((CASES / f"{name}.json").read_text(encoding="utf-8"))


def amounts(report):
    return report["单套净用"]["金额"], report["本批首次支出"]["金额"]


def rows(report):
    return {row["料号"]: row for row in report["用料"]}


class BatchTests(unittest.TestCase):
    def test_revisions(self):
        for rev, count, net, first in (("A", 4, 505, 2520), ("M", 4, 505, 2520), ("B", 2, 495, 2470)):
            with self.subTest(rev=rev):
                plan = load(rev)
                copy = deepcopy(plan)
                report = evaluate(plan)
                self.assertEqual(plan, copy)
                self.assertEqual(len(plan["bom"]), count)
                self.assertEqual(amounts(report), (net, first))
                self.assertEqual(report["费用状态"], "通过")
                self.assertEqual(report["含板合计"], first + 800)
                self.assertEqual(report["本批首次支出"]["余量"], 3400 - first)
                self.assertEqual(report["单套净用"]["余量"], 600 - net)
                if rev != "A":
                    self.assertEqual(report["本批首次支出"]["相对基线增量"], first - 2520)
                    self.assertEqual(report["单套净用"]["相对基线增量"], net - 505)

    def test_stock_and_spare(self):
        plan = load("A")
        line = rows(evaluate(plan))[plan["bom"]["R1"]]
        self.assertEqual(line["位号"], ["R1", "R2"])
        self.assertEqual([line[k] for k in ("本批需用", "整批备损", "取用库存", "缺口", "需购", "新购余料")],
                         [6, 2, 2, 6, 10, 4])
        self.assertEqual([lot["可用"] for lot in line["库存批次"]], [2, 0])
        self.assertEqual((line["单套净用"], line["新购净用金额"], line["货款"]), (10, 30, 50))

    def test_new_batch_recompute(self):
        plan = load("A")
        plan.update(boards=65, assemblies=60, assembly_fen=12000, board_fen=2000)
        plan["limits"]["first_fen"] = 50000
        report = evaluate(plan)
        # 60 颗传感器，59 颗电容，120 颗电阻。两店电阻同价，蓝店合寄。
        self.assertEqual(amounts(report), (460 + 12 + 2 * 4, 60 * 460 + 59 * 12 + 120 * 4 + 300 + 12000 + 100))
        self.assertEqual(report["费用状态"], "通过")
        self.assertEqual(report["打板片数"], 65)

    def test_quantity_tiers(self):
        for n, gap, buy, left, used, goods, a, b in (
                (1, 3, 10, 7, 90, 300, 900, 120), (3, 11, 15, 4, 275, 375, 975, 440)):
            with self.subTest(n=n):
                plan = load("lot")
                plan.update(boards=n, assemblies=n)
                report = evaluate(plan)
                self.assertEqual([x["本批首次支出"] for x in report["方案比较"]], [a, b])
                self.assertEqual(amounts(report), (160, b))
                self.assertEqual(report["方案比较"][0]["相对选中渠道增支"], a - b)
                plan["parts"]["FOUR"]["offers"][1]["state"] = "out"
                line = evaluate(plan)["用料"][0]
                self.assertEqual([line[k] for k in ("缺口", "需购", "新购余料", "新购净用金额", "货款")],
                                 [gap, buy, left, used, goods])

    def test_full_stock_and_unknown_value(self):
        plan = load("lot")
        part = plan["parts"]["FOUR"]
        part["stock"][0]["qty"] = 14
        report = evaluate(plan)
        self.assertEqual(amounts(report), (None, 0))
        self.assertEqual(report["费用状态"], "未通过")
        part["stock_fen"] = 21
        report = evaluate(plan)
        self.assertEqual(amounts(report), (84, 0))
        self.assertEqual(report["分店"], {})
        self.assertEqual(report["用料"][0]["需购"], 0)
        self.assertEqual(report["费用状态"], "通过")

    def test_inventory_ineligible(self):
        for change in ({"state": "pending"}, {"state": "received"}, {"state": "unfit"}, {"process": "手焊"}):
            plan = load("lot")
            plan["parts"]["FOUR"]["stock"][0].update(change)
            self.assertEqual(evaluate(plan)["用料"][0]["缺口"], 12)

    def test_extras_merge_against_one_inventory(self):
        plan = load("lot")
        plan["extras"]["FOUR"] = 2
        line = evaluate(plan)["用料"][0]
        self.assertEqual((line["每套件数"], line["本批需用"], line["缺口"]), (6, 18, 17))

    def test_budget_precedes_cheapest_store(self):
        plan = load("lot")
        plan["limits"]["unit_fen"] = 130
        report = evaluate(plan)
        self.assertEqual(amounts(report), (100, 975))
        self.assertEqual(report["用料"][0]["店铺"], "甲")
        self.assertEqual(report["费用状态"], "通过")

    def test_merge_shipping_and_supply_fallback(self):
        for name in ("stockout", "fallback"):
            self.assertEqual(load(name)["revision"], "A")
            self.assertEqual(load(name)["bom"], load("A")["bom"])
        lost = evaluate(load("stockout"))
        self.assertEqual(lost["费用状态"], "未通过")
        self.assertEqual(amounts(lost), (None, None))
        self.assertIn("U1", lost["阻塞"][0])
        self.assertIsNone(lost["本批首次支出"]["相对基线增量"])
        plan = load("fallback")
        result = evaluate(plan)
        self.assertEqual(amounts(result), (553, 2994))
        self.assertEqual(result["本批首次支出"]["相对基线增量"], 474)
        self.assertEqual(result["单套净用"]["相对基线增量"], 48)
        self.assertEqual(result["运费合计"], 650)
        self.assertEqual(result["分店"]["黄店"]["货款"], 3 * 530 + 6 * 4)
        self.assertEqual(rows(result)[plan["bom"]["R1"]]["店铺"], "黄店")

    def test_supply_evidence(self):
        for change in ({"state": "quote"}, {"state": "sample"}, {"state": "out"}, {"available": None},
                       {"lead_days": None}, {"lead_days": 8}, {"valid_until": "2026-04-17"},
                       {"quoted_on": "2026-04-19"}, {"tiers": [[1, None]]}):
            with self.subTest(change=change):
                plan = load("A")
                plan["as_of"] = "2026-04-18"
                plan["parts"][plan["bom"]["U1"]]["offers"][0].update(change)
                result = evaluate(plan)
                self.assertEqual(result["费用状态"], "未通过")
                self.assertIsNone(result["本批首次支出"]["金额"])
        plan = load("A")
        plan["parts"][plan["bom"]["U1"]]["offers"][0]["state"] = "accepted"
        self.assertEqual(amounts(evaluate(plan)), (505, 2520))

    def test_pack_quantity_and_ship_fee(self):
        plan = load("lot")
        a, b = plan["parts"]["FOUR"]["offers"]
        a["available"] = 14
        b["state"] = "sample"
        self.assertEqual(evaluate(plan)["费用状态"], "未通过")
        a["available"] = 15
        del plan["shipping_fen"]["甲"]
        result = evaluate(plan)
        self.assertEqual(result["费用状态"], "未通过")
        self.assertIsNone(result["本批首次支出"]["金额"])

    def test_known_overage_with_missing_charge(self):
        plan = load("A")
        plan["tooling_fen"] = None
        plan["limits"]["first_fen"] = 2000
        report = evaluate(plan)
        self.assertEqual(report["本批首次支出"]["判定"], "超限")
        self.assertIsNone(report["本批首次支出"]["金额"])
        self.assertTrue(report["待核"])


class TechnicalTests(unittest.TestCase):
    def test_host_pullups(self):
        for rev, host in (("A", None), ("M", True), ("B", False), ("B", None)):
            plan = load(rev)
            plan["pullups"]["SCL"]["host"] = host
            self.assertEqual(evaluate(plan)["费用状态"], "未通过")

    def test_limits(self):
        for case, expected, error in (("precision", 260, 5000), ("precision-tight", 410, 2500)):
            result = evaluate(load(case))
            self.assertEqual(amounts(result), (expected, expected + 100))
            self.assertEqual(result["选料对照"][0]["极限对照"]["误差_mlx"]["最坏值"], error)
            self.assertEqual(result["费用状态"], "通过")
        result = evaluate(load("precision-blocked"))
        self.assertEqual(result["费用状态"], "未通过")
        self.assertIsNone(result["改料复核候选"])
        rejected = {row["候选"]: row for row in result["选料对照"]}
        self.assertEqual(rejected["DEMO-STD"]["极限对照"]["误差_mlx"]["余量"], -2000)
        self.assertEqual(rejected["DEMO-LOW"]["极限对照"]["耐压_mV"]["余量"], -65)
        self.assertIn("转改版", " ".join(rejected["DEMO-SIDE"]["淘汰原因"]))
        self.assertIn("独立保护", " ".join(rejected["DEMO-BARE"]["淘汰原因"]))
        self.assertIn("询样", " ".join(result["方案比较"][-1]["费用受阻"]))

    def test_hard_failures_block_savings(self):
        for change in ({"pins": "P4-P1"}, {"process": "手焊"}, {"fault_ok": None}, {"fault_ok": False},
                       {"function": "侧视"}, {"ratings": {}}, {"protection": []}):
            plan = load("precision-tight")
            plan["parts"]["DEMO-PRO"].update(change)
            self.assertEqual(evaluate(plan)["费用状态"], "未通过")

    def test_substitute_is_diagnostic(self):
        plan = load("precision")
        plan["parts"]["DEMO-STD"]["offers"][0].update(state="out", available=0)
        report = evaluate(plan)
        self.assertEqual(report["费用状态"], "未通过")
        self.assertEqual(report["改料复核候选"]["替换"], {"DEMO-STD": "DEMO-PRO"})
        self.assertEqual(report["改料复核候选"]["本批首次支出"], 510)
        self.assertEqual(plan["bom"]["U1"], "DEMO-STD")
        plan["requirements"]["DEMO-STD"]["locked"] = True
        self.assertIsNone(evaluate(plan)["改料复核候选"])

    def test_common_part_must_still_protect(self):
        plan = load("architecture")
        plan["limits"] = {"unit_fen": 2000, "first_fen": 5800}
        plan["parts"]["CORE"]["protection"] = []
        result = evaluate(plan)
        self.assertIsNone(result["改料复核候选"])
        self.assertTrue(all(r["约束受阻"] for r in result["方案比较"]))

    def test_tradeoff_does_not_hide_better_option(self):
        plan = load("architecture")
        plan["limits"] = {"unit_fen": 2000, "first_fen": 5800}
        plan["parts"]["PACK"].update(stock_fen=910, stock=[
            {"lot": "Spare", "state": "counted", "qty": 3, "reserved": 0, "loss": 0, "process": "贴装"}
        ])
        report = evaluate(plan)
        self.assertEqual(report["费用状态"], "未通过")
        self.assertEqual(report["改料复核候选"]["替换"], {"MODULE": "SINGLE"})
        self.assertEqual(report["方案比较"][1]["本批首次支出"], 2800)

    def test_no_budget_and_zero_delta(self):
        plan = load("architecture")
        report = evaluate(plan)
        self.assertEqual(report["费用状态"], "未通过")
        self.assertIsNone(report["单套净用"]["限额"])
        self.assertEqual(report["本批首次支出"]["相对基线增量"], 0)
        self.assertIn("60.00%", report["成本提示"][0])
        self.assertEqual([(o["单套净用"], o["本批首次支出"]) for o in report["方案比较"]],
                         [(1500, 5500), (1000, 6800), (1000, 4000)])
        plan["limits"] = plan["suggested"]
        result = evaluate(plan)
        self.assertEqual(result["单套净用"]["余量"], -300)
        self.assertIn("本批首次支出超限", result["方案比较"][1]["费用受阻"])

    def test_display_driver_and_reprice(self):
        plan = load("architecture")
        plan["limits"] = plan["suggested"]
        plan["bom"].update(D1="DISPLAY", U2="DRIVER")
        plan["parts"] = {"CORE": plan["parts"]["CORE"], "DISPLAY": plan["parts"]["SINGLE"],
                         "DRIVER": plan["parts"]["PACK"]}
        common = plan["requirements"].pop("MODULE")
        for code, price in (("DISPLAY", 100), ("DRIVER", 300)):
            plan["parts"][code]["function"] = code
            plan["parts"][code]["offers"][0].update(moq=1, tiers=[[1, price]])
            plan["requirements"][code] = dict(common, function=code, alternatives=[])
        report = evaluate(plan)
        self.assertEqual(amounts(report), (1000, 4000))
        self.assertEqual(report["本批首次支出"]["相对基线增量"], -1500)
        self.assertEqual(report["费用状态"], "通过")
        for price, expected in ((None, (None, None)), (600, (1300, 4900))):
            plan["parts"]["DRIVER"]["offers"][0]["tiers"][0][1] = price
            report = evaluate(plan)
            self.assertEqual(amounts(report), expected)
            self.assertEqual(report["费用状态"], "未通过")

    def test_declared_imbalance(self):
        plan = load("A")
        plan["imbalance"] = "尚未核实传感端高占比的原因"
        self.assertEqual(evaluate(plan)["费用状态"], "未通过")

    def test_reject_malformed(self):
        for update in ({"boards": 2}, {"assemblies": True}, {"source": ""}, {"as_of": "2026-02-29"},
                       {"limits": {"unit_fen": 1.5}}, {"shipping_fen": {"未列店": 0}},
                       {"revision": " 空格"}, {"other": 123}, {"bom": {"R1": "FOUR", "r1": "FOUR"}}):
            with self.subTest(update=update), self.assertRaises(ValueError):
                evaluate(dict(load("lot"), **update))
        for change in ({"pack": 0}, {"available": False}, {"state": "maybe"},
                       {"tiers": [[1, 1], [1, 2]]}, {"valid_until": "2026-04-15"}):
            plan = load("lot")
            plan["parts"]["FOUR"]["offers"][0].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                evaluate(plan)

    def test_lot_and_sku_identity(self):
        plan = load("lot")
        stock = plan["parts"]["FOUR"]["stock"]
        stock.append(dict(stock[0], lot="counted-01"))
        with self.assertRaises(ValueError):
            evaluate(plan)
        stock.pop()
        stock[0]["loss"] = 2
        with self.assertRaises(ValueError):
            evaluate(plan)
        plan = load("A")
        plan["parts"][plan["bom"]["C1"]]["offers"][0]["sku"] = "bl-001"
        with self.assertRaises(ValueError):
            evaluate(plan)


if __name__ == "__main__":
    unittest.main()
