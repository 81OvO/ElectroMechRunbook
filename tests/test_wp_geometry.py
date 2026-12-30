"""Physical WP screening. Synthetic perturbations never change evidence files."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import unittest

import shapely as sh

from emrgeo.assembly import artwork, inventory
from emrgeo.metal import decode, mechanical
from emrgeo.review import compare, inspect
from emrgeo.wp_assembly import _silk
from emrgeo.wp_delta import _pads, _surface
from emrgeo.wp_fault import _flash, _overlaps, _replace, exchange
from emrgeo.wp_geometry import _intent, _polygon
from wp_contract import pads

AUX = {"Q2.E1", "Q2.E2", "Q2.C", "R8.1", "R8.2", "C7.1", "C7.2"}


def path(case):
    return Path(__file__).resolve().parents[1] / "examples" / case / "inspect.json"


def nominal(case):
    components, locators = _intent(case)
    return dict(components=components, locators=locators, layers=2,
                geometry_check=dict(worklight=True))


def synthetic_top(case):
    """One simple independent top-paste plot, without any claimed CLI proof."""
    rows = ["G04 Layer: TOP_PASTE_MASK*", "%FSLAX45Y45*%", "%MOMM*%"]
    for i, (uid, p) in enumerate(pads(case).items(), 10):
        if p["paste"]:
            w, h = p["size_mm"]
            if uid.startswith("D2."):
                w, h = w-.1, h-.1
            rows.extend([f"%ADD{i}R,{w:.5f}X{h:.5f}*%", f"G54D{i}*", _flash(p)])
    return "\n".join(rows + ["M02*", ""])


class WorklightGeometry(unittest.TestCase):
    def test_external_inventory_and_plated_slots(self):
        for case, count, fitted, expected in (("WP", 84, 20, 75), ("WPT", 84, 20, 75), ("WM", 91, 23, 82),
                                              ("WU", 91, 20, 75), ("WD", 91, 20, 75)):
            with self.subTest(case=case):
                model = nominal(case)
                self.assertEqual(sum(c["fit"] for c in model["components"]), fitted)
                physical = [p for c in model["components"] for p in c["pads"]]
                self.assertEqual((len(physical), sum(p["paste"] for p in physical)), (count, expected))
                self.assertEqual(len(model["locators"]), 2)
                self.assertEqual([p["layers"] for p in physical if p["process"] == "HAND"], [[1, 2]]*4)
                self.assertEqual([p["paste"] for p in physical if p["process"] == "PROBE"], [False]*5)
                nets = [p["net"] for p in physical if not p["electrical_net"]]
                self.assertEqual(len(set(nets)), len(nets))
                self.assertIn("OPEN/U2.3", nets)
                self.assertEqual("NC/U1.8" in nets, case in ("WP", "WPT"))

    def test_five_pads_move_and_seven_windows_change_independently(self):
        delta = _pads(nominal("WPT"), nominal("WM"))
        self.assertEqual(set(delta["added"]), AUX)
        self.assertEqual(delta["updated"]["U1.8"], {"net": ["NC/U1.8", "AUX"]})
        for i in range(1, 6):
            a, b = delta["updated"][f"J2.{i}"]["x"]
            self.assertAlmostEqual(b-a, 2.54)
        reduced = _pads(nominal("WM"), nominal("WD"))
        self.assertEqual(reduced["updated"], {uid: {"paste": [True, False]} for uid in AUX})
        self.assertFalse(reduced["added"] or reduced["removed"])

    def test_synthetic_75_apertures_identify_both_defects(self):
        correct = synthetic_top("WD")
        replaced, edits = _replace(correct)
        moved, same_tool = _replace(correct, translate_only=True)
        self.assertEqual(edits["removed"]["size_mm"], [1.78, 3.15])
        self.assertEqual(edits["added"]["size_mm"], [1.1, .8])
        self.assertEqual(same_tool["added"]["tool"], same_tool["removed"]["tool"])
        self.assertEqual(same_tool["added"]["size_mm"], same_tool["removed"]["size_mm"])
        catalog, states = inventory.catalog(nominal("WD"), dict(non_bom_features=["J2"]))
        for raw, expected in ((correct, set()), (replaced, {"Q2.E2"}), (moved, {"Q2.E1", "Q2.E2"}),
                              (synthetic_top("WM"), AUX)):
            operations, _ = artwork._parse(raw, "TOP_PASTE_MASK")
            rows = [dict(row, id=f"paste:T:{i}", kind="paste", side="T", layer=1)
                    for i, row in enumerate(operations)]
            report = inventory.assign(rows, catalog, states)
            self.assertEqual(report["summary"]["paste_windows"], 82 if raw == synthetic_top("WM") else 75)
            self.assertEqual({r["pad"] for r in report["dnp_paste"]}, expected)
            missing = [r["uid"] for r in report["mismatches"] if r["kind"] == "paste"
                       and r["reason"] == "count"]
            self.assertEqual(missing, ["F1.1"] if raw in (replaced, moved) else [])
            if raw in (replaced, moved):
                measured = _overlaps(rows, catalog)
                self.assertEqual(set(measured["touched_pads"]), expected)
                self.assertEqual(measured["merged_regions"], 75)
                self.assertFalse(measured["overlapping_windows"])

    def test_one_tick_fill_drift_and_duplicate_are_rejected(self):
        regions, fills = [], []
        for i in range(6):
            poly = [[i, 0], [i+.5, 0], [i+.5, 1], [i, 1]]
            fills.append(dict(native_id=str(i), net="GND", layer=2, holes=[], poly=poly))
            vertices = [decode._tick(p) for p in poly+poly[:1]]
            regions.append(dict(layer=2, dark=True, raw_index=i, vertices=vertices))
        board = dict(fills=fills)
        issues = []
        self.assertEqual(decode._worklight_contours(regions, board, issues)["matched"], 6)
        self.assertFalse(issues)
        for j in (0, 1):
            rows = deepcopy(regions)
            if j == 0:
                rows[0]["vertices"][1] = (50001, 0)
            else:
                rows[0]["vertices"] = rows[1]["vertices"]
            issues = []
            self.assertEqual(decode._worklight_contours(rows, board, issues)["matched"], 5)
            self.assertIn("WP_FILL_CONTOUR", [r["code"] for r in issues])

    def test_fault_challenge_rejects_ambiguous_source(self):
        for raw in (synthetic_top("WM"), synthetic_top("WD").replace(_flash(pads("WD")["F1.1"]), "")):
            with self.assertRaisesRegex(ValueError, "WD"):
                _replace(raw)

    def test_slot_track_clearance_has_own_rule(self):
        model = nominal("WP")
        model.update(outline=[[0, 0], [58, 0], [58, 34], [0, 34]], tracks=[dict(native_id="trace")],
                     rules=dict(edge=.5, annular=.15, hole_gap=.3, npth_gap=.2, slot_track=.29972))
        track = dict(id=0, i=0, model_id="t0", net="VBUS", layer=1, w=.28, a=[10.6, 6.86], b=[10.6, 6.29])
        geom = sh.LineString([track["a"], track["b"]]).buffer(.14)
        data = dict(items=[dict(kind="track", geom=geom, net="VBUS", layer=1, id="t0")],
                    tracks=[track], drills=[dict(a=[10.11, 5.79], b=[10.11, 5.79], expected="J1.NP1",
                                                 d=.6, plated=False, net="")])
        findings = []
        result = mechanical.margins(model, data, findings)
        self.assertEqual([f["code"] for f in findings], ["MECHANICAL_SLOT_TRACK"])
        self.assertAlmostEqual(result["summary"]["min_slot_track_mm"], .260071424927486)
        self.assertEqual(findings[0]["native_id"], "trace")

    def test_exact_polygon_and_interleaved_fill_export(self):
        raw = "\n".join(("G04 Layer: BOTTOM*", "%FSLAX45Y45*%", "%MOMM*%", "%ADD10O,0.9X2.0*%",
                         "G04 PolygonModel Start*", "G36*", "G01X0Y0D02*", "G01X100000Y0D01*",
                         "G01X100000Y100000D01*", "G01X0Y0D01*", "G37*", "G04 Pad Start*",
                         "G54D10*", "G01X150000Y150000D03*", "G04 Pad End*", "M02*"))
        self.assertEqual([row["kind"] for row in decode._layer(raw, "BOTTOM", 2, worklight=True)],
                         ["region", "pad"])
        with self.assertRaisesRegex(ValueError, "nested"):
            list(decode._layer(raw, "BOTTOM", 2))
        with self.assertRaisesRegex(ValueError, "nested"):
            list(decode._layer(raw.replace("G04 PolygonModel", "G04 Via"), "BOTTOM", 2, worklight=True))
        with self.assertRaises(ValueError):
            _polygon([0, 0, "L", 1, 0, 2, 1, 0, 1], "open")

    def test_no_equal_area_shortcut_or_duplicate_stroke(self):
        a, b = sh.box(0, 0, 1, 1), sh.box(1, 0, 2, 1)
        moved = _surface([a], [b])
        self.assertEqual(moved["before_mm2"], moved["after_mm2"])
        self.assertFalse(moved["same_area_shape"])
        self.assertEqual(moved["xor_mm2"], 2.)
        doubled = _surface([a], [a, a])
        self.assertFalse(doubled["same_operations"])
        self.assertEqual(doubled["xor_mm2"], 0.)

    def test_circle_effective_diameter_includes_stroke(self):
        probe = dict(op="flash", shape="C", line=12, poly=sh.Point(9.05, 8.36).buffer(.50508/2))
        findings = []
        result = _silk("WP", dict(T=[probe], B=[]), findings)
        self.assertAlmostEqual(result["POL_J1.A1+B12"]["diameter_delta_mm"], .00508)
        self.assertIn("POL_J1.A1+B12", [x["uid"] for x in findings if x["code"] == "WP_SILK_SHAPE"])


class WorklightCaptures(unittest.TestCase):
    def test_all_five_native_captures(self):
        for case, count, vias, expected in (("WP", 84, 22, 75), ("WPT", 84, 22, 75), ("WM", 91, 27, 82),
                                            ("WD", 91, 27, 75), ("WU", 91, 27, 82)):
            with self.subTest(case=case):
                result = inspect(path(case), full=True)
                self.assertTrue(result["complete"])
                self.assertFalse(result["release"] or result.get("synthetic"))
                stages = result["stages"]
                copper, process = stages["metal"], stages["assembly"]
                self.assertEqual(len(copper["terminals"]), count)
                self.assertEqual(len(process["worklight"]["pads"]), count)
                self.assertEqual(copper["summary"]["drills"], vias+6)
                self.assertEqual(copper["summary"]["plated"], vias+4)
                contours = copper["artwork"]["region_screen"]["native_contours"]
                self.assertEqual(contours["matched"], 6)
                self.assertEqual(len({r["native_id"] for r in contours["contours"]}), 6)
                self.assertTrue(all(p["complete"] for p in copper["terminals"].values()))
                for key in ("opens", "shorts", "incomplete_walls", "orphan_holes", "near_overlaps",
                            "exact_overlaps", "track_owner_errors", "unreached_fills"):
                    self.assertEqual(copper["summary"][key], 0, key)
                self.assertEqual(process["summary"]["paste_windows"], expected)
                self.assertEqual(process["summary"]["mask_windows"], count+8)
                self.assertEqual(process["summary"]["silk_paste_windows"], 0)
                self.assertEqual(process["summary"]["silk_mask_windows"], 0)
                self.assertEqual((result["status"], process["status"]), ("fail", "fail"))
                issues = [r for r in process["findings"] if r["code"] == "WP_MASK_RADIAL"]
                self.assertEqual(len(issues), 4)
                self.assertEqual({(r["uid"], r["face"]) for r in issues},
                                 {(f"J1.NP{i}", side) for i in (1, 2) for side in "TB"})
                for entry in issues:
                    self.assertAlmostEqual(entry["actual_mm"], .039987946478, places=11)
                    self.assertLess(entry["margin_mm"], 0)
                    self.assertEqual(entry["vertices"], 512)
                self.assertAlmostEqual(copper["summary"]["min_npth_copper_mm"], .200099990002)
                self.assertAlmostEqual(copper["summary"]["min_slot_annular_mm"], .15)
                self.assertLess(copper["summary"]["min_disk_annular_margin_mm"], 0)
                self.assertIn("WP_J1_PROCESS", [r["code"] for r in copper["findings"]])
                self.assertEqual(stages["signals"]["summary"]["applicable"], False)
                self.assertEqual({r["pad"] for r in process["inventory"]["dnp_paste"]},
                                 AUX if case == "WU" else set())
                if case == "WU":
                    self.assertEqual(result["status"], "fail")
                    self.assertEqual(process["summary"]["paste_expected"], 75)
                else:
                    self.assertEqual([r["code"] for r in result["issues"]].count("WP_J1_PROCESS"), 1)
                    self.assertEqual({r["code"] for r in result["issues"]},
                                     {"WP_J1_PROCESS", "WP_MASK_RADIAL"})
                    self.assertEqual(len(result["issues"]), 5)

    def test_direct_copper_and_stencil_deltas(self):
        for first, second in (("WPT", "WM"), ("WM", "WD")):
            with self.subTest(pair=(first, second)):
                result = compare(path(first), path(second), full=True)
                self.assertTrue(result["comparable"], result["incomparable_fields"])
                self.assertEqual(result["relation"], "direct")
                self.assertEqual(result["status"], "fail")
                self.assertEqual([r["code"] for r in result["issues"]].count("WP_MASK_RADIAL"), 8)
                self.assertEqual(len(result["issues"]), 10)
                change = result["changes"]["manufacturing"]
                self.assertEqual(set(change["paste_added"]), AUX if second == "WM" else set())
                self.assertEqual(set(change["paste_removed"]), AUX if second == "WD" else set())
                if second == "WD":
                    self.assertTrue(change["drills"]["same"] and change["same_track_geometry"])
                    self.assertTrue(all(v["same_area_shape"] and v["same_operations"] for k, v in
                                        change["layers"].items() if k != "paste_T"))

    def test_nonadjacent_snapshots_cannot_claim_increment(self):
        report = compare(path("WP"), path("WM"))
        self.assertFalse(report["comparable"])
        self.assertIn("direct_parent", report["incomparable_fields"])
        self.assertIsNone(report["changes"])

    def test_in_memory_exchange_preserves_source(self):
        home = path("WD")
        sources = [home, *(home.parent/"native"/n for n in ("proof.json", "gerber.zip", "readback.json"))]
        hashes = {p: sha256(p.read_bytes()).hexdigest() for p in sources}
        result = exchange(home)
        self.assertTrue(result["synthetic"])
        self.assertFalse(result["release"])
        self.assertEqual(result["synthetic_windows"], 75)
        self.assertEqual(result["status"], "fail")
        self.assertEqual(result["unexpected"], ["Q2.E2"])
        self.assertEqual(result["missing"], ["F1.1"])
        moved = exchange(home, translate_only=True)
        self.assertEqual(moved["unexpected"], ["Q2.E1", "Q2.E2"])
        self.assertEqual(moved["missing"], ["F1.1"])
        for row in (result, moved):
            self.assertEqual((row["original_d03"], row["synthetic_d03"], row["merged_regions"]),
                             (75, 75, 75))
            self.assertEqual(row["overlapping_windows"], [])
            self.assertEqual(row["unexpected"], row["touched_pads"])
            self.assertEqual(row["source_status"], "fail")
            self.assertEqual(len(row["source_issues"]), 5)
        self.assertEqual(hashes, {p: sha256(p.read_bytes()).hexdigest() for p in sources})
        blocked = exchange(path("WU"))
        self.assertFalse(blocked["synthetic"])
        self.assertEqual(blocked["status"], "error")
        self.assertIn("DNP_PASTE", [row["code"] for row in blocked["source_issues"]])

    def test_live_terminal_net_and_orientation_conflicts(self):
        from emrgeo.board import adapt
        case = path("WPT")
        folder = case.parent / "native"
        spec = json.loads(case.read_bytes())
        rb, plan = (json.loads((folder/name).read_bytes()) for name in ("readback.json", "plan.json"))
        original = next((folder/"project/pcb").glob("*.epcb2")).read_bytes()
        for ref, number, change in (("Q1", "E2", {"net": "PRI"}), ("U2", "3", {"net": "V5F"}),
                                    ("J1", "SH1", {"relativeAngle": 0}), ("R2", "1", {"rotation": 0})):
            with self.subTest(ref=ref, pin=number):
                # Copy only the Python value. The original files and proof stay untouched.
                wrong = deepcopy(rb)
                row, = [r for r in wrong["detail"] if (r["ref"], r["number"]) == (ref, number)]
                row.update(change)
                with self.assertRaisesRegex(ValueError, f"{ref}[.]{number}"):
                    adapt(plan, wrong, spec, spec["profile"], pcb_bytes=original)


if __name__ == "__main__":
    unittest.main()
