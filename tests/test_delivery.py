"""交付附表的合成输入、概率、实收与退出码回归。只使用 Python 标准库。"""

from contextlib import redirect_stdout
from copy import deepcopy
from decimal import Decimal
from fractions import Fraction
from hashlib import sha256
from io import StringIO
import json
from math import comb
from pathlib import Path
import unittest
from unittest.mock import patch

import emr
from delivery import _binomial
from planner import evaluate


CASES = Path(__file__).resolve().parents[1] / "examples" / "delivery"


def load(case="ready"):
    return json.loads((CASES / f"{case}.json").read_text(encoding="utf-8"))


def cli(data):
    text = data if isinstance(data, str) else json.dumps(data)
    output = StringIO()
    with patch.object(Path, "read_text", return_value=text), redirect_stdout(output):
        exit_code = emr.main(["plan", "test.json"])
    return exit_code, json.loads(output.getvalue())


def issues(item):
    return {issue["code"] for issue in item["issues"]}


def batch(n, due, first, repair, minimum=None):
    plan = load()
    plan.update(assemblies=n, boards=n)
    plan["parts"]["DEMO-CELL"]["offers"][0]["available"] = n
    plan["limits"]["first_fen"] = 1000 * n + 2100
    plan["delivery"].update(due=due, first_pass_bp=first, repair_success_bp=repair,
                            min_delivery_bp=minimum)
    return plan


class ForecastTests(unittest.TestCase):
    def test_forecast_and_inherited_costs(self):
        plan = load()
        copy = deepcopy(plan)
        report = evaluate(plan)
        self.assertEqual(plan, copy)
        self.assertEqual(report["费用状态"], "通过")
        item = report["delivery"]
        self.assertEqual(item["revision"], plan["revision"])
        canonical = json.dumps(plan, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        self.assertEqual(item["input_sha256"], sha256(canonical.encode()).hexdigest())
        self.assertTrue(item["eligible"])
        self.assertFalse(item["release"])
        self.assertEqual(item["issues"], [])
        self.assertIsNone(item["observed"])
        self.assertEqual(item["basis"]["pretest_fen"], report["本批首次支出"]["金额"])
        self.assertEqual(item["basis"]["pcb_fen"], report["板费"])
        self.assertEqual(report["含板合计"], 23100)
        e = item["expected"]
        self.assertEqual((e["final_bp"], e["repairs"], e["qualified"]), ("9600", "1.68", "20.16"))
        self.assertEqual(e["total_fen"], "25872")
        self.assertEqual(e["rounded_fen_per_qualified"], 1283)
        self.assertEqual(e["rounded_fen_per_delivery"], 1311)
        self.assertTrue(e["probability_enough"].startswith("0.795604380982933917"))
        self.assertTrue(e["probability_short"].startswith("0.204395619017066082"))
        self.assertTrue(e["capped_deliveries"].startswith("19.735677663475768"))
        self.assertTrue(e["mean_gate"])
        self.assertIsNone(e["risk_gate"])
        self.assertIn("缺交风险", e["risk_note"])

    def test_lower_price_does_not_make_short_batch_eligible(self):
        code, report = cli(load("short"))
        self.assertEqual(code, 1)
        self.assertEqual(report["费用状态"], "未通过")
        self.assertIn("EXPECTED_SHORT", " ".join(report["阻塞"]))
        item = report["delivery"]
        self.assertEqual(issues(item), {"EXPECTED_SHORT"})
        self.assertFalse(item["eligible"])
        self.assertEqual(item["basis"]["pretest_fen"], 18900)
        e = item["expected"]
        self.assertEqual((e["final_bp"], e["repairs"], e["qualified"]), ("9500", "2.1", "19.95"))
        self.assertEqual(e["total_fen"], "23940")
        self.assertEqual(e["rounded_fen_per_qualified"], 1200)
        self.assertEqual(e["rounded_fen_per_delivery"], 1221)
        self.assertTrue(e["probability_enough"].startswith("0.716971844817084468"))
        self.assertFalse(e["mean_gate"])

    def test_risk_threshold_separate_from_expected_quantity(self):
        risk = load("risk")
        self.assertEqual(cli(risk)[0], 1)
        self.assertEqual(issues(evaluate(risk)["delivery"]), {"RISK_SHORT"})
        cheap = load("short")
        cheap["delivery"]["min_delivery_bp"] = 9500
        self.assertEqual(issues(evaluate(cheap)["delivery"]), {"EXPECTED_SHORT", "RISK_SHORT"})
        for minimum, ok in ((0, True), (7500, True), (7501, False), (10000, False)):
            item = evaluate(batch(2, 1, 5000, 0, minimum))["delivery"]
            self.assertTrue(item["expected"]["mean_gate"])
            self.assertEqual(item["expected"]["risk_gate"], ok)
            self.assertEqual(item["eligible"], ok)

    def test_exact_binomial_against_full_distribution(self):
        for n in range(1, 14):
            for p in (Fraction(0), Fraction(1, 10**4), Fraction(1, 2), Fraction(7, 10),
                      Fraction(99999999, 10**8), Fraction(1)):
                weights = [comb(n, k) * p**k * (1 - p)**(n - k) for k in range(n + 1)]
                for due in range(1, n + 1):
                    enough, capped = _binomial(n, due, p)
                    self.assertEqual(enough, sum(weights[due:]))
                    self.assertEqual(capped, sum(min(k, due) * w for k, w in enumerate(weights)))

    def test_extreme_tails_never_round_to_certainty(self):
        item = evaluate(batch(10000, 1, 9999, 9999, 10000))["delivery"]
        self.assertEqual(issues(item), {"RISK_SHORT"})
        self.assertEqual(Decimal(item["expected"]["probability_short"]), Decimal("1e-80000"))
        self.assertLess(Decimal(item["expected"]["probability_enough"]), 1)
        item = evaluate(batch(10000, 10000, 1, 0, 0))["delivery"]
        self.assertEqual(issues(item), {"EXPECTED_SHORT"})
        self.assertEqual(Decimal(item["expected"]["probability_enough"]), Decimal("1e-40000"))

    def test_zero_and_full_yield(self):
        e = evaluate(batch(1, 1, 0, 0, 1))["delivery"]["expected"]
        self.assertEqual((e["qualified"], e["probability_enough"], e["capped_deliveries"]), ("0", "0", "0"))
        self.assertIsNone(e["fen_per_qualified"])
        self.assertIsNone(e["fen_per_delivery"])
        for first, repair, count in ((0, 10000, "3"), (10000, 0, "0")):
            item = evaluate(batch(3, 2, first, repair, 10000))["delivery"]
            self.assertTrue(item["eligible"])
            e = item["expected"]
            self.assertEqual((e["repairs"], e["qualified"], e["probability_enough"]), (count, "3", "1"))
            self.assertEqual(e["capped_deliveries"], "2")

    def test_do_not_round_expected_amount_or_count_early(self):
        plan = batch(1, 1, 9999, 9999)
        plan["delivery"].update(test_fen=0, repair_fen=1, retest_fen=0)
        item = evaluate(plan)["delivery"]
        self.assertEqual(issues(item), {"EXPECTED_SHORT"})
        e = item["expected"]
        self.assertEqual((e["final_bp"], e["qualified"], e["total_fen"]),
                         ("9999.9999", "0.99999999", "5100.0001"))
        plan = batch(2, 1, 10000, 0)
        plan.update(assembly_fen=0, board_fen=1)
        plan["delivery"].update(test_fen=0, repair_fen=0, retest_fen=0)
        e = evaluate(plan)["delivery"]["expected"]
        self.assertEqual((e["fen_per_qualified"], e["rounded_fen_per_qualified"]), ("900.5", 901))

    def test_no_iid_no_probability_or_capped_average(self):
        plan = load("risk")
        plan["delivery"]["assume_iid"] = False
        code, result = cli(plan)
        self.assertEqual(code, 1)
        item = result["delivery"]
        self.assertEqual(issues(item), {"NON_IID"})
        e = item["expected"]
        self.assertEqual((e["qualified"], e["total_fen"]), ("20.16", "25872"))
        for key in ("probability_enough", "probability_short", "risk_gate", "capped_deliveries",
                    "fen_per_delivery"):
            self.assertIsNone(e[key])


class ReconciliationTests(unittest.TestCase):
    def test_observed_accepted_and_one_short(self):
        plan = load("observed")
        code, report = cli(plan)
        self.assertEqual(code, 0)
        item = report["delivery"]
        a = item["observed"]
        self.assertEqual((a["first_pass"], a["repairs"], a["retest_pass"], a["qualified"]), (19, 2, 1, 20))
        self.assertEqual((a["received"], a["shortage"], a["total_fen"], a["fen_per_delivery"]),
                         (20, 0, 26000, "1300"))
        obs = plan["delivery"]["observed"]
        obs["units"][19]["retest_pass"] = False
        obs["receipt"]["accepted_ids"].pop()
        code, report = cli(plan)
        self.assertEqual(code, 1)
        self.assertEqual(issues(report["delivery"]), {"OBSERVED_SHORT"})
        a = report["delivery"]["observed"]
        self.assertEqual((a["qualified"], a["received"], a["shortage"], a["total_fen"]), (19, 19, 1, 26000))

    def test_zero_received_is_not_unknown(self):
        plan = load("observed")
        obs = plan["delivery"]["observed"]
        obs["receipt"]["accepted_ids"] = []
        code, result = cli(plan)
        self.assertEqual(code, 1)
        a = result["delivery"]["observed"]
        self.assertEqual((a["received"], a["shortage"], a["total_fen"]), (0, 20, 26000))
        self.assertIsNone(a["fen_per_delivery"])
        self.assertIsNone(a["rounded_fen_per_delivery"])
        for no_record in (dict(obs["receipt"], evidence=None), None):
            obs["receipt"] = no_record
            code, result = cli(plan)
            self.assertEqual(code, 1)
            self.assertEqual(issues(result["delivery"]), {"MISSING_RECEIPT"})
            a = result["delivery"]["observed"]
            self.assertIsNone(a["received"])
            self.assertIsNone(a["shortage"])
            self.assertEqual(a["total_fen"], 26000)

    def test_all_failed_still_pay_for_full_rework_and_retest(self):
        plan = load("observed")
        obs = plan["delivery"]["observed"]
        for row in obs["units"]:
            row.update(first_pass=False, retest_pass=False)
        obs["receipt"]["accepted_ids"] = []
        code, result = cli(plan)
        self.assertEqual(code, 1)
        a = result["delivery"]["observed"]
        self.assertEqual((a["qualified"], a["repairs"], a["total_fen"]), (0, 21, 33600))
        self.assertIsNone(a["fen_per_qualified"])
        self.assertIsNone(a["fen_per_delivery"])

    def test_null_test_evidence_or_incomplete_batch(self):
        for partial in (True, False):
            plan = load("observed")
            units = plan["delivery"]["observed"]["units"]
            if partial:
                units.pop()
            else:
                units[1]["evidence"] = None
            code, report = cli(plan)
            self.assertEqual(code, 1)
            self.assertEqual(issues(report["delivery"]), {"MISSING_TEST"})
            self.assertIsNone(report["delivery"]["observed"])

    def test_missing_observed_fields_are_structural_errors(self):
        for where, keys in (("batch", ("units", "revision", "receipt")),
                            ("unit", ("id", "first_pass", "retest_pass", "evidence")),
                            ("receipt", ("revision", "accepted_ids", "evidence"))):
            for key in keys:
                plan = load("observed")
                obs = plan["delivery"]["observed"]
                obj = {"batch": obs, "unit": obs["units"][20], "receipt": obs["receipt"]}[where]
                del obj[key]
                with self.subTest(section=where, key=key):
                    self.assertEqual(cli(plan)[0], 2)

    def test_impossible_test_or_receipt(self):
        for change in ({"id": "a02"}, {"first_pass": 1}, {"retest_pass": False},
                       {"evidence": " "}, {"id": True}, {"final_pass": True}):
            plan = load("observed")
            plan["delivery"]["observed"]["units"][0].update(change)
            self.assertEqual(cli(plan)[0], 2)
        for ids in (["A21"], ["A22"], ["A02", "A02"], ["a01"], [False], 20,
                    [f"A{k:02d}" for k in range(1, 22)]):
            plan = load("observed")
            plan["delivery"]["observed"]["receipt"]["accepted_ids"] = ids
            self.assertEqual(cli(plan)[0], 2)
        plan = load("observed")
        units = plan["delivery"]["observed"]["units"]
        units[-1]["retest_pass"] = None
        self.assertEqual(cli(plan)[0], 2)
        units[-1]["retest_pass"] = False
        units.append(dict(units[-1], id="A22"))
        self.assertEqual(cli(plan)[0], 2)

    def test_revision_binding(self):
        for path in ("delivery", "tests", "receipt"):
            plan = load("observed")
            cfg = plan["delivery"]
            obs = cfg["observed"]
            target = {"delivery": cfg, "tests": obs, "receipt": obs["receipt"]}[path]
            target["revision"] = "OTHER"
            code, result = cli(plan)
            self.assertEqual(code, 1)
            item = result["delivery"]
            self.assertIn("REVISION_MISMATCH", issues(item))
            if path == "delivery":
                self.assertIsNone(item["expected"])
            if path == "receipt":
                self.assertIsNone(item["observed"]["received"])
            else:
                self.assertIsNone(item["observed"])


class ContractTests(unittest.TestCase):
    def test_original_plan_unsupported_attachment_and_tampering(self):
        plan = load()
        cfg = plan.pop("delivery")
        plain = evaluate(plan)
        self.assertNotIn("delivery", plain)
        plan["delivery"] = dict(cfg, start=21, pretest_fen=21000, pcb_fen=2100)
        report = evaluate(plan)
        self.assertEqual(report.pop("delivery")["expected"]["total_fen"], "25872")
        self.assertEqual(plain, report)
        for change in ({"start": 20}, {"pretest_fen": 18900}, {"pcb_fen": 0}):
            plan["delivery"] = dict(cfg, **change)
            code, report = cli(plan)
            self.assertEqual(code, 1)
            self.assertEqual(issues(report["delivery"]), {"BASIS_MISMATCH"})
            self.assertIsNone(report["delivery"]["expected"])
            self.assertEqual(report["含板合计"], 23100)
        for bad in (None, [], {}, dict(cfg, schema="delivery-v2"), dict(cfg, final_bp=9600)):
            plan["delivery"] = bad
            self.assertEqual(cli(plan)[0], 2)

    def test_missing_fees_are_not_free(self):
        for key in ("assembly_fen", "tooling_fen", "board_fen", "test_fen", "repair_fen", "retest_fen"):
            plan = load("observed")
            target = plan if key in plan else plan["delivery"]
            target[key] = None
            code, result = cli(plan)
            self.assertEqual(code, 1)
            item = result["delivery"]
            self.assertIn("MISSING_FEE", issues(item))
            for name in ("expected", "observed"):
                self.assertIsNone(item[name]["total_fen"])
                self.assertIsNone(item[name]["fen_per_delivery"])
            if target is not plan:
                del target[key]
                self.assertEqual(cli(plan)[0], 1)
        plan = load()
        plan["parts"]["DEMO-CELL"]["offers"][0]["tiers"][0][1] = None
        plan["delivery"].update(pretest_fen=21000, pcb_fen=2100)
        plan["board_fen"] = None
        result = evaluate(plan)
        self.assertIsNone(result["本批首次支出"]["金额"])
        self.assertIsNone(result["delivery"]["basis"]["pretest_fen"])
        self.assertIsNone(result["delivery"]["basis"]["pcb_fen"])
        self.assertIsNone(result["delivery"]["expected"]["total_fen"])

    def test_attached_forecast_cannot_override_budget_or_offer_bad_alternative(self):
        plan = load()
        plan["limits"]["first_fen"] = 20999
        result = evaluate(plan)
        self.assertFalse(result["delivery"]["eligible"])
        self.assertEqual(result["费用状态"], "未通过")
        plan = load("../plans/architecture")
        plan["limits"] = {"unit_fen": 2000, "first_fen": 5800}
        self.assertIsNotNone(evaluate(plan)["改料复核候选"])
        plan["delivery"] = dict(load("short")["delivery"], revision=plan["revision"], due=3)
        result = evaluate(plan)
        self.assertIsNone(result["改料复核候选"])
        self.assertFalse(result["delivery"]["eligible"])
        for row in result["方案比较"]:
            self.assertIn("EXPECTED_SHORT", " ".join(row["费用受阻"]))

    def test_invalid_parameters(self):
        for change in ({"start": 22}, {"start": True}, {"due": 0}, {"due": 22}, {"due": "20"},
                       {"test_fen": -1}, {"repair_fen": False}, {"retest_fen": 10**18 + 1},
                       {"first_pass_bp": 10001}, {"repair_success_bp": -1}, {"min_delivery_bp": True},
                       {"min_delivery_bp": 10001}, {"assume_iid": 1}, {"observed": {}},
                       {"first_pass_bp": 9200.0}, {"final_yield_bp": 9600}):
            plan = load()
            plan["delivery"].update(change)
            with self.subTest(change=change):
                self.assertEqual(cli(plan)[0], 2)
        for name in ("schema", "revision", "due", "first_pass_bp", "repair_success_bp", "assume_iid"):
            plan = load()
            del plan["delivery"][name]
            self.assertEqual(cli(plan)[0], 2)
        self.assertEqual(cli(batch(10001, 10000, 9999, 9999))[0], 2)
        duplicate = json.dumps(load()).replace('"due": 20', '"due": 20, "due": 19')
        code, result = cli(duplicate)
        self.assertEqual(code, 2)
        self.assertNotIn("delivery", result)

    def test_invalid_attachment_keeps_diagnostics_after_parsing(self):
        for case in ("invalid", "observed"):
            plan = load(case)
            if case == "observed":
                del plan["delivery"]["observed"]["receipt"]
            code, result = cli(plan)
            self.assertEqual((code, result["检查结果"]), (2, "错误"))
            item = result["delivery"]
            self.assertEqual(item["revision"], plan["revision"])
            self.assertEqual(item["status"], "unknown")
            self.assertFalse(item["eligible"])
            self.assertFalse(item["release"])
            text = json.dumps(plan, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            self.assertEqual(item["input_sha256"], sha256(text.encode()).hexdigest())
            self.assertEqual(item["issues"], [
                {"code": "INPUT_ERROR", "path": "$", "message": result["原因"]},
            ])


if __name__ == "__main__":
    unittest.main()
