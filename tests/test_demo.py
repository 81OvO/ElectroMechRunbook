"""WM replay contracts. Always inspect original, co-revision board evidence."""
from copy import deepcopy
import json
from pathlib import Path
import unittest

import current
import planner
from emrgeo.review import _run

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def sample(name):
    return json.loads((EXAMPLES / "worklight" / (name + ".json")).read_bytes())


class Delivery(unittest.TestCase):
    def test_same_wm_plan(self):
        plan = json.loads((EXAMPLES / "plans/WM.json").read_bytes())
        sim = sample("delivery-ready")
        for key in ("revision", "bom", "boards", "assemblies", "requirements", "as_of", "process"):
            self.assertEqual(plan[key], sim[key])
        self.assertEqual(len(sim["bom"]), 23)
        self.assertIsNone(planner.evaluate(plan)["含板合计"])

    def test_cost_once(self):
        r = planner.evaluate(sample("delivery-ready"))
        self.assertEqual((r["单套净用"]["金额"], r["本批首次支出"]["金额"], r["板费"]), (3226, 24811, 2300))
        d = r["delivery"]
        self.assertTrue(d["eligible"])
        self.assertFalse(d["release"])
        self.assertIsNone(d["observed"])
        self.assertEqual(d["expected"]["total_fen"], "27951")
        self.assertEqual(d["expected"]["rounded_fen_per_delivery"], 14027)

    def test_risk_only(self):
        plan = sample("delivery-ready")
        plan["delivery"]["min_delivery_bp"] = 9950
        self.assertEqual(plan, sample("delivery-risk"))
        d = planner.evaluate(plan)["delivery"]
        self.assertEqual([i["code"] for i in d["issues"]], ["RISK_SHORT"])
        self.assertFalse(d["eligible"])
        self.assertTrue(d["expected"]["mean_gate"])
        self.assertEqual(d["expected"]["probability_enough"], "0.99275")

    def test_missing_board_cost(self):
        plan = sample("delivery-ready")
        plan["board_fen"] = None
        d = planner.evaluate(plan)["delivery"]
        self.assertIn("MISSING_FEE", [i["code"] for i in d["issues"]])
        self.assertIsNone(d["expected"]["total_fen"])


class WorklightCurrent(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report, cls.ctx = _run(EXAMPLES / "WM/inspect.json", full=True)

    def setUp(self):
        self.spec = sample("current-ready")

    def check_block(self, code, ctx=None):
        c = current.evaluate(self.spec, ctx or self.ctx, self.report)
        self.assertIn(code, [i["code"] for i in c["issues"]])
        self.assertEqual(c["cases"], [])
        self.assertIsNone(c["evidence"])

    def test_actual_bundle(self):
        c = current.evaluate(self.spec, self.ctx, self.report)
        self.assertEqual(c["status"], "pass")
        self.assertFalse(c["release"])
        e = c["evidence"]
        self.assertEqual(e["common_slot"]["id"], "J1.SH1")
        self.assertIsNone(e["common_via"])
        self.assertEqual(len({p["island"] for p in e["supply"]["endpoints"].values()}), 1)
        self.assertEqual([v["xy_mm"] for v in e["vias"]], [[21.15, 1.85], [24.65, 1.85]])
        self.assertEqual([v["islands"]["2"] for v in e["vias"]], [e["common_slot"]["islands"]["2"]] * 2)
        self.assertEqual([x["drop_uV_exact"] for x in c["cases"]], ["720", "900", "800"])
        self.assertTrue(all(x["conservation"]["exact"] and x["drop_ok"] for x in c["cases"]))
        self.assertEqual(len([i for i in self.report["issues"] if i["code"] == "WP_MASK_RADIAL"]), 4)

    def test_each_open(self):
        self.spec["limit_each_mA"] = 80
        self.assertEqual(self.spec, sample("current-open"))
        c = current.evaluate(self.spec, self.ctx, self.report)
        self.assertEqual([(x["failed"], x["via"], x["over_mA_exact"]) for x in c["issues"]],
                         [("v3", "v4", "20"), ("v4", "v3", "20")])
        self.assertEqual([x["current_mA_exact"] for x in c["cases"][0]["branches"]], ["60", "40"])

    def test_other_proof(self):
        self.spec["proof_sha256"] = "0"*64
        self.check_block("MISMATCH")

    def test_other_archive(self):
        self.spec["archive_sha256"] = "0"*64
        self.check_block("MISMATCH")

    def test_other_port(self):
        self.spec["supply"]["pads"][0] = "J1.B4+A9"
        self.check_block("MISMATCH")

    def test_vbus_has_no_bundle(self):
        self.spec["bundle"].update(path="supply", at="F1.1")
        self.check_block("MISMATCH")

    def test_no_common_slot(self):
        del self.spec["bundle"]["common_slot"]
        self.check_block("MISMATCH")

    def test_slot_not_via(self):
        self.spec["bundle"]["vias"][1].update(id="J1.SH2", xy_mm=[17.325, 6.29])
        self.spec["via_uohm"]["J1.SH2"] = self.spec["via_uohm"].pop("v4")
        self.check_block("MISMATCH")

    def test_omitted_via(self):
        self.spec["bundle"]["vias"].pop()
        del self.spec["via_uohm"]["v4"]
        self.check_block("OUT_OF_SCOPE")

    def test_mixed_islands(self):
        self.spec["bundle"]["vias"][0].update(id="v0", xy_mm=[10, 11.95])
        self.spec["via_uohm"]["v0"] = self.spec["via_uohm"].pop("v3")
        self.check_block("OUT_OF_SCOPE")

    def test_slot_or_via_drift(self):
        for tag, field, wrong in [("J1.SH1", "plated", False), ("J1.SH2", "a", [17.325, 6.82]),
                                  ("v4", "xy", [24.651, 1.85]), ("v3", "d", .301)]:
            with self.subTest(tag=tag, field=field):
                drills = deepcopy(self.ctx["cam"]["drills"])
                next(d for d in drills if d["expected"] == tag)[field] = wrong
                self.check_block("MISMATCH", dict(self.ctx, cam=dict(self.ctx["cam"], drills=drills)))

    def test_missing_resistance(self):
        self.spec["via_uohm"]["v4"] = None
        self.check_block("UNKNOWN")

    def test_slot_rejected_outside_wm(self):
        m4 = json.loads((EXAMPLES / "current-m4.json").read_bytes())
        m4["bundle"].pop("common_via")
        m4["bundle"]["common_slot"] = "J1.SH1"
        result, ctx = _run(EXAMPLES / "M4/inspect.json", full=True)
        c = current.evaluate(m4, ctx, result)
        self.assertEqual(c["issues"][0]["code"], "OUT_OF_SCOPE")
        self.assertFalse(c["cases"])
