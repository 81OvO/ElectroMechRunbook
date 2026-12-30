"""Fresh synthetic native inputs. No files or reports are borrowed from the example boards."""
from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from examples.geometry import fixture
from emrgeo.intake import load
from emrgeo.review import inspect, compare

try:
    import shapely
    import numpy
except ImportError:
    shapely = None


PASTE = "Gerber_TopPasteMaskLayer.GTP"
TOP = "Gerber_TopLayer.GTL"
BOTTOM = "Gerber_BottomLayer.GBL"
MASK = "Gerber_BottomSolderMaskLayer.GBS"
PTH = "Drill_PTH_Through.DRL"
NPTH = "Drill_NPTH_Through.DRL"
BOARD = "project/pcb/Test.epcb2"


def change_plot(name, old, new):
    def change(plots):
        if old not in plots[name]:
            raise AssertionError(old)
        plots[name] = plots[name].replace(old, new, 1)
    return change


def change_pad(ref, number, **updates):
    def change(files, rb, plan):
        records = files[BOARD].decode().splitlines()
        selected = False
        for i, record in enumerate(records):
            h, data = record.split("||", 1)
            tag = json.loads(h)["type"]
            body = json.loads(data[:-1])
            if tag == "DOCHEAD":
                selected = body["uuid"] == "fp_"+ref
            if selected and tag == "PAD" and body["num"] == number:
                body.update(updates)
                records[i] = h+"||"+fixture.text(body)+"|"
                files[BOARD] = "\n".join(records).encode()
                return
        raise AssertionError((ref, number))
    return change


def part(plan, ref):
    return next(row for row in plan["parts"] if row["ref"] == ref)


def pin(c, num):
    return next(row for row in c["pins"] if row["id"] == num)


@unittest.skipUnless(shapely is not None, "needs optional geometry dependencies")
class MixedLands(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.work = Path(work.name)
        self.seq = 0

    def case(self, state="D", **options):
        self.seq += 1
        return fixture.write(self.work/str(self.seq), state, **options)

    def report(self, state="D", **options):
        report = inspect(self.case(state, **options), full=True)
        self.assertFalse(report["release"])
        self.assertFalse(any(f["code"] in {"INTAKE_DIGEST", "INTAKE_EXPORT", "INTAKE_PROJECT"}
                             for f in report["stages"]["intake"]["findings"]))
        return report

    def blocked(self, text, **options):
        try:
            report = self.report(**options)
        except ValueError as exc:
            self.assertIn(text, str(exc))
            return
        self.assertIn(report["status"], ("unknown", "fail"))
        messages = [f for stage in report["stages"].values() for f in stage["findings"]]
        self.assertIn(text, str(messages))

    def test_physical_counts_and_electrical_nodes_are_distinct(self):
        for state, count, logic, paste, fitted in (("P", 26, 25, 17, 3), ("M", 33, 31, 24, 6),
                                                    ("D", 33, 31, 17, 3)):
            with self.subTest(state=state):
                report = self.report(state)
                self.assertEqual((report["status"], report["complete"], report["synthetic"]),
                                 ("pass", True, True))
                stages = report["stages"]
                intake = stages["intake"]
                geom = intake["geometry_check"]
                self.assertEqual((geom["native_pads"], geom["logical_terminals"]), (count, logic))
                self.assertEqual((geom["native_slots"], geom["native_npth"]), (4, 2))
                self.assertEqual(geom["terminals"]["Q1.E"], {"net": "GND", "pads": ["Q1.E1", "Q1.E2"]})
                self.assertEqual(len(geom["processes"]["PROBE"]), 5)
                self.assertEqual(len(intake["placement"]["machine"]), fitted)
                self.assertTrue(intake["placement"]["machine_verified"])
                self.assertEqual(set(intake["placement"]["hand"]), {"J1.SH"+str(i) for i in range(1, 5)})
                self.assertNotIn("J2", intake["placement"]["machine"])
                self.assertIn("J1", intake["placement"]["machine"])
                self.assertEqual(len(geom["processes"]["TOP"]), paste)
                for margin in geom["slot_annular_mm"].values():
                    self.assertAlmostEqual(margin, .15)
                mask = stages["assembly"]["summary"]
                self.assertEqual((mask["paste_windows"], mask["paste_expected"]), (paste, paste))
                self.assertEqual((mask["mask_windows"], mask["mask_expected"]), (count+8, count+8))
                self.assertEqual(mask["mask_bottom_windows"], 6)
                self.assertEqual(mask["component_holes"], 6)
                self.assertEqual(mask["unassigned_windows"], 0)
                metal = stages["metal"]
                self.assertEqual(len(metal["terminals"]), count)
                self.assertEqual(metal["summary"]["plated"], 4)
                self.assertEqual(len(metal["nets"]["GND"]["groups"]), 1)
                self.assertEqual(metal["summary"]["incomplete_walls"], 0)
                self.assertAlmostEqual(metal["summary"]["min_slot_annular_mm"], .15)
                self.assertEqual(len([m for m in metal["mechanical"]["measurements"]
                                      if m["kind"] == "slot_annular"]), 8)
                for d in metal["mechanical"]["drills"]:
                    self.assertEqual(d["layers"], [1, 2] if d["plated"] else [])
                    if d["plated"]:
                        self.assertEqual(d["net"], "GND")
                        self.assertEqual(len(metal["terminals"][d["expected"]]["roots"]), 1)
                    else:
                        self.assertNotIn(d["expected"], metal["terminals"])
                        self.assertFalse(d["net"])
                nc = [n for n in metal["nets"] if n.startswith("NC/")]
                self.assertEqual(len(nc), 6)
                self.assertEqual(len({metal["terminals"][n[3:]]["roots"][0] for n in nc}), 6)

    def test_probe_shift_and_unchanged_dnp_copper(self):
        p, m, d = (self.case(state) for state in "PMD")
        report = compare(p, m)
        self.assertTrue(report["comparable"])
        self.assertAlmostEqual(report["changes"]["components"]["updated"]["J2"]["x_mm"]["delta"], 2.54)
        a, _ = load(m)
        b, _ = load(d)
        self.assertEqual(a["board"]["tracks"], b["board"]["tracks"])
        for first, second in zip(a["board"]["components"], b["board"]["components"]):
            self.assertEqual([p["poly"] for p in first["pads"]], [p["poly"] for p in second["pads"]])
        self.assertEqual(set(b["board"]["geometry_check"]["processes"]["DNP"]),
                         {"Q2.E1", "Q2.E2", "Q2.C", "R8.1", "R8.2", "C7.1", "C7.2"})

    def test_slot_orientation_rotation_and_rectangular_land(self):
        def turn(plan):
            c = part(plan, "J1")
            c["pose"][2] = 90
            for p in c["pins"] + c["locators"]:
                x, y = p["at"]
                p["at"] = [y, -x]
                if "size" in p:
                    p["size"].reverse()
                if "slot" in p:
                    p["slot"].reverse()
            pin(c, "SH2")["shape"] = "rect"
            next(p for p in plan["pads"] if p["id"] == "J1.SH2")["shape"] = "rect"
        report = self.report(on_plan=turn)
        self.assertEqual(report["status"], "pass")
        self.assertEqual(report["stages"]["metal"]["summary"]["slots"], 4)

    def test_native_unsupported_or_moved_stack(self):
        for tag, fields in (
                ("SH2", {"padAngle": 90}), ("SH2", {"specialPad": [{"layerId": 2}]}),
                ("SH1", {"backdrillOverride": 1.5}), ("NP1", {"borePosition": [1, 0]}),
                ("SH4", {"padOffsetX": .1}), ("NP1", {"centerX": 1}),
                ("NP2", {"defaultPad": {"padType": "ELLIPSE", "width": 100, "height": 100}})):
            with self.subTest(tag=tag, fields=fields):
                self.blocked("J1."+tag, on_capture=change_pad("J1", tag, **fields))

    def test_native_unknown_drill_and_plating_swaps_block(self):
        self.blocked("LAYER_SPAN", on_capture=change_pad("J1", "SH2", hole={"holeType": "CUSTOM"}))
        for tag, fields in (("SH1", {"holeOffsetX": 1.5}), ("SH1", {"holeOffsetY": .1}),
                            ("SH2", {"holeRotation": 45}), ("SH2", {"holeAngle": 90}),
                            ("SH3", {"hole": {"holeType": "SLOT", "width": 1, "height": 2}})):
            with self.subTest(tag=tag, fields=fields):
                report = self.report(on_capture=change_pad("J1", tag, **fields))
                problem = report["stages"]["intake"]["findings"][0]
                self.assertEqual(report["status"], "fail")
                self.assertEqual((problem["code"], problem["id"]), ("HOLE_INVENTORY", "land_"+tag))
        for name, flag in (("NP1", True), ("SH2", False)):
            with self.subTest(name=name):
                self.blocked("LAYER_INVENTORY", on_capture=change_pad("J1", name, plated=flag))

    def test_dropped_slot_or_locator_cannot_reduce_contract(self):
        self.blocked("requires 12 SMT", on_plan=lambda p: part(p, "J1")["locators"].pop())
        self.blocked("requires 12 SMT", on_plan=lambda p: part(p, "J1")["pins"].pop())
        self.blocked("LAYER_SPAN", on_plan=lambda p: pin(part(p, "J1"), "SH1").update(slot=[600, 600]))
        self.blocked("slot", on_capture=lambda f, b, p: pin(part(p, "J1"), "SH1").update(slot=[600, 600]))
        self.blocked("annular", on_plan=lambda p: p.update(annular=151))

    def test_native_pad_net_and_second_emitter_checked_individually(self):
        def swap(files, rb, plan):
            for row in rb["after"]:
                if row["ref"] == "Q2":
                    row["padNets"][1]["net"] = "AUX"
        self.blocked("Q2.E2", on_capture=swap)

        def pad_net(files, rb, plan):
            lines = files[BOARD].splitlines()
            i, = [i for i, s in enumerate(lines) if b'"PAD_NET"' in s and b"board_Q2" in s and b"land_E2" in s]
            lines[i] = lines[i].replace(b'"GND"', b'"AUX"')
            files[BOARD] = b"\n".join(lines)
        self.blocked("Q2.E2", on_capture=pad_net)
        self.blocked("Q2.E2", on_plan=lambda p: pin(part(p, "Q2"), "E2").update(terminal="E2"))
        self.blocked("Q2.E1/E2/C", on_plan=lambda p: part(p, "Q2")["pins"].pop(1))

    def test_wrong_mapping_in_each_netlist_or_schematic(self):
        def pcb_net(files, rb, plan):
            data = json.loads(rb["pcbList"])
            data["components"]["part_Q2"]["pinInfoMap"]["E2"]["net"] = "AUX"
            rb["pcbList"] = fixture.text(data)

        def net(files, rb, plan):
            data = json.loads(files["JLCEDA.net"])
            data["components"]["part_Q2"]["pinInfoMap"]["E"]["net"] = "AUX"
            rb["sheetNetlist"] = fixture.text(data)
            files["JLCEDA.net"] = fixture.dump(data)

        def protel(files, rb, plan):
            files["Protel2.net"] = files["Protel2.net"].replace(b"Q2-E ", b"Q2-E2 ")

        def nc(files, rb, plan):
            rb["details"][0]["pins"][2]["noConnect"] = False
        for name, mutation in (("INTAKE_NET", pcb_net), ("INTAKE_NET", net),
                               ("INTAKE_PROTEL", protel), ("INTAKE_SCH", nc)):
            with self.subTest(mutation=mutation.__name__):
                self.blocked(name, on_capture=mutation)

    def test_joined_or_mislabelled_nc_is_not_a_bus(self):
        self.blocked("connector net", on_plan=lambda p: pin(part(p, "J1"), "B8").update(isolation="OPEN/J1.B8"))
        extra = "%ADD90C,0.20*%\nG54D90*\nG01X900000Y500000D02*\nG01X1000000Y500000D01*\nM02*"
        report = self.report(on_plots=change_plot(TOP, "M02*", extra))
        self.assertEqual(report["status"], "fail")
        shorts = report["stages"]["metal"]["shorts"]
        self.assertEqual(shorts[0]["nets"], ["NC/J1.A6", "NC/J1.B7"])

    def test_unrouted_shell_or_emitter_is_open_even_with_matching_native_and_cam(self):
        for a, b, key in (([8000, 9000], [13000, 9000], "J1.SH2"),
                          ([32000, 12000], [32000, 14000], "Q2.E2")):
            with self.subTest(key=key):
                def disconnect(plan):
                    plan["lines"] = [t for t in plan["lines"] if (t["a"], t["b"]) != (a, b)]
                report = self.report(on_plan=disconnect)
                self.assertEqual(report["stages"]["intake"]["status"], "pass")
                metal = report["stages"]["metal"]
                self.assertEqual(metal["opens"], ["GND"])
                self.assertIn(key, str(metal["nets"]["GND"]["groups"]))

    def test_wrong_drill_geometry_cannot_pass_on_count_or_centre(self):
        for before, after in (("X3.00000Y8.45000G85X3.00000Y9.55000", "X2.45000Y9.00000G85X3.55000Y9.00000"),
                              ("Y8.45000G85", "Y8.55000G85"), ("T1C0.60000", "T1C0.55000")):
            with self.subTest(after=after):
                self.blocked("unmatched or ambiguous drill", on_plots=change_plot(PTH, before, after))
        self.blocked("DRILL_MISSING", on_plots=lambda plots: plots.pop(NPTH))
        self.blocked("DRILL_MISMATCH", on_plots=change_plot(PTH, ";TYPE=PLATED", ";TYPE=NON_PLATED"))
        self.blocked("unmatched or ambiguous drill", on_plots=change_plot(NPTH, "X3.00000", "X3.10000"))

    def test_bottom_shell_and_mask_cannot_be_assumed_from_top(self):
        self.blocked("missing_flash", on_plots=change_plot(BOTTOM, "G01X300000Y900000D03*", ""))
        for xy in ("X300000Y900000", "X300000Y500000"):
            with self.subTest(position=xy):
                self.blocked("WINDOW_INVENTORY", on_plots=change_plot(MASK, "G01"+xy+"D03*", ""))
        self.blocked("WINDOW_INVENTORY", on_plots=change_plot(MASK, "C,0.68", "C,0.63"))
        self.blocked("pad_aperture", on_plots=change_plot(BOTTOM, "O,0.9X2.0", "R,0.9X2.0"))
        self.blocked("MECHANICAL_SLOT_ANNULAR", on_plots=change_plot(BOTTOM, "O,0.9X2.0", "O,0.8X2.0"))

    def test_native_mask_faces_are_required_at_board_and_mixed_footprint(self):
        for doc in ("pcb", "fp_J1"):
            for layer in (5, 6):
                with self.subTest(document=doc, layer=layer):
                    def disable(files, rb, plan):
                        lines = files[BOARD].splitlines()
                        active = None
                        for i, line in enumerate(lines):
                            h, row = line.split(b"||")
                            tag = json.loads(h)
                            if tag["type"] == "DOCHEAD":
                                active = json.loads(row[:-1])["uuid"]
                            if active == doc and tag.get("id") == fixture.text(["LAYER", layer]):
                                lines[i] = line.replace(b'"use":true', b'"use":false')
                                files[BOARD] = b"\n".join(lines)
                                return
                        raise AssertionError((doc, layer))
                    self.blocked("LAYER_INACTIVE", on_capture=disable)

    def test_edge_hole_to_hole_and_npth_copper_limits(self):
        for rule, delta, code in (("edge", 2701, "HOLE_EDGE"), ("edge", 2551, "COPPER_EDGE"),
                                  ("hole_gap", 2851, "HOLE_GAP"), ("npth_gap", 1451, "NPTH_COPPER")):
            with self.subTest(rule=rule, limit=delta):
                self.blocked("MECHANICAL_"+code, on_plan=lambda p: p.update({rule: delta}))
        self.blocked("GKO outline", on_plots=change_plot("Gerber_BoardOutlineLayer.GKO", "X4200000", "X4201000"))

    def test_slot_edge_tangency_then_partial_overhang_retains_signed_distance(self):
        # SH1 at X=3.00 mm, hole width .60, oval outer width .90.
        for left, hole, copper in ((2700, 0, -.15), (2800, -.10, -.25)):
            with self.subTest(frame_left=left):
                report = self.report(on_plan=lambda p: p["board"].__setitem__(0, left))
                metal = report["stages"]["metal"]
                self.assertEqual(metal["status"], "fail")
                self.assertAlmostEqual(metal["summary"]["min_hole_edge_mm"], hole)
                self.assertAlmostEqual(metal["summary"]["min_copper_edge_mm"], copper)

    def test_npth_cannot_cut_copper_or_plate(self):
        added = "%ADD90C,0.20*%\nG54D90*\nG01X300000Y500000D02*\nG01X500000Y500000D01*\nM02*"
        self.blocked("npth_intersects_copper", on_plots=change_plot(TOP, "M02*", added))

    def test_same_count_wrong_dnp_window_reports_both_owners(self):
        bad = change_plot(PASTE, "G01X2200000Y300000D03*", "G01X3200000Y1400000D03*")
        report = self.report(on_plots=bad)
        self.assertEqual(report["stages"]["intake"]["status"], "pass")
        assembly = report["stages"]["assembly"]
        self.assertEqual(assembly["status"], "fail")
        self.assertEqual(assembly["summary"]["paste_windows"], 17)
        rows = assembly["inventory"]
        self.assertEqual(rows["dnp_paste"][0]["pad"], "Q2.E2")
        self.assertIn("F1.1", str(rows["mismatches"]))

    def test_old_m_paste_on_d_flags_exactly_seven_dnp_windows(self):
        def old(plots):
            plots[PASTE] = fixture.artwork(fixture.plan_for("M"))[PASTE]
        report = self.report(on_plots=old)
        self.assertEqual(report["stages"]["intake"]["status"], "pass")
        assembly = report["stages"]["assembly"]
        self.assertEqual(assembly["summary"]["dnp_paste_windows"], 7)
        self.assertEqual({r["pad"] for r in assembly["inventory"]["dnp_paste"]},
                         {"Q2.E1", "Q2.E2", "Q2.C", "R8.1", "R8.2", "C7.1", "C7.2"})

    def test_even_off_centre_paste_over_hand_probe_or_locator_is_excluded(self):
        for xy, expected in (("X340000Y900000", "J1.SH1"), ("X754000Y1800000", "J2.1"),
                             ("X300000Y500000", "J1.NP1")):
            with self.subTest(pad=expected):
                report = self.report(on_plots=change_plot(PASTE, "M02*", "G01"+xy+"D03*\nM02*"))
                assembly = report["stages"]["assembly"]
                self.assertEqual(assembly["status"], "fail")
                self.assertEqual(assembly["inventory"]["excluded_paste"][0]["pad"], expected)

    def test_native_suppression_is_required_even_when_cam_is_clean(self):
        for ref, num in (("J1", "SH1"), ("J2", "4"), ("Q2", "E2"), ("C7", "1")):
            with self.subTest(pad=ref+"."+num):
                def change(files, rb, plan):
                    change_pad(ref, num, topPasteExpansion=0, bottomPasteExpansion=0)(files, rb, plan)
                    row, = [r for r in rb["detail"] if r["ref"] == ref and r["number"] == num]
                    row["expansion"].update(topPasteMask=0, bottomPasteMask=0)
                self.blocked("paste suppression", on_capture=change)

    def test_machine_table_must_exclude_probe_and_dnp_and_stale_coordinates(self):
        def wrong(files, rb, plan):
            files["machine.csv"] = files["pnp.csv"]
        self.blocked("INTAKE_MACHINE", on_capture=wrong)

        no_table = self.report(on_capture=lambda files, rb, plan: files.pop("machine.csv"))
        self.assertFalse(no_table["stages"]["intake"]["placement"]["machine_verified"])

        def old(files, rb, plan):
            files["pnp.csv"] = fixture.capture("P", fixture.plan_for("P"))[0]["pnp.csv"]
        self.blocked("INTAKE_PNP", on_capture=old)
        self.blocked("probe pitch", on_plan=lambda p: pin(part(p, "J2"), "3").update(at=[5079, 0]))

    def test_individual_stencil_reduction_and_limits(self):
        def inset(plan):
            pin(part(plan, "F1"), "1")["paste_inset_um"] = 50
        report = self.report(on_plan=inset)
        self.assertEqual(report["status"], "pass")
        ledger = report["stages"]["assembly"]["inventory"]["ledger"]
        aperture, = [r for r in ledger if r["uid"] == "F1.1" and r["kind"] == "paste"]
        self.assertAlmostEqual(aperture["area_mm2"], .7*.7)
        self.blocked("WINDOW_INVENTORY", on_plan=inset,
                     on_plots=change_plot(PASTE, "R,0.7X0.7", "R,0.8X0.8"))
        self.blocked("F1.1", on_plan=inset,
                     on_capture=change_pad("F1", "1", topPasteExpansion=0, bottomPasteExpansion=0))
        for ref, num, value in (("F1", "1", 400), ("F1", "2", -1), ("F1", "2", False),
                                ("Q2", "E2", 50), ("J1", "SH1", 10), ("J2", "1", 10)):
            with self.subTest(ref=ref, num=num, value=value):
                self.blocked("invalid paste inset", on_capture=lambda f, b, plan:
                             pin(part(plan, ref), num).update(paste_inset_um=value))

    def test_unknown_object_or_geometry_contract_is_blocked(self):
        self.blocked("unsupported geometry", on_plan=lambda p: p.update(geometry="other"))
        self.blocked("unsupported plan", on_plan=lambda p: p.update(forgotten_slots=[]))
        self.blocked("shape", on_capture=lambda f, b, p: pin(part(p, "Q1"), "C").update(shape="polygon"))
        self.blocked("physical pad", on_plan=lambda p: pin(part(p, "J1"), "SH4").update(process="TOP"))


if __name__ == "__main__":
    unittest.main()
