"""Offline entry point and shape-level checks on two independent synthetic boards."""
from contextlib import redirect_stdout
from importlib.util import find_spec
from io import StringIO
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

import emr
from examples.general_geometry.generate import build, locks

AVAILABLE = find_spec("shapely") and find_spec("numpy")
if AVAILABLE:
    from emrgeo.discovery import discover, nets
    from emrgeo.general import guard, inspect
    from emrgeo.plots import role, excellon, gerber

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def cli(*args):
    with redirect_stdout(StringIO()) as stream:
        code = emr.main(list(map(str, args)))
    return code, json.loads(stream.getvalue())


def codes(report):
    return {i["code"] for i in report["issues"]}


def edit(path, old, new):
    value = path.read_text(encoding="ascii")
    assert old in value
    path.write_text(value.replace(old, new), encoding="ascii")


@unittest.skipUnless(AVAILABLE, "requires geometry dependencies")
class GeneralTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.base = build(self.root / "original")

    def inspect(self, path=None):
        return inspect(discover(path or self.base))

    def lock(self, spec, child=None):
        return guard(discover(self.base), discover(child or self.base), spec)

    def test_two_layer_clean(self):
        code, out = cli("inspect", self.base)
        self.assertEqual((code, out["issues"], out["release"]), (0, [], False))
        self.assertEqual(out["summary"]["layers"], 2)

    def test_four_layer_x2(self):
        p = build(self.root/"new", "quartz")
        self.assertFalse((p/"pads.csv").exists())
        out = self.inspect(p)
        self.assertEqual(out["status"], "pass")
        self.assertGreater(out["summary"]["reference_segments"], 2)

    def test_clean_zip_arbitrary_names(self):
        z = self.root/"top.zip"
        with ZipFile(z, "w") as archive:
            for i, path in enumerate(sorted(self.base.iterdir())):
                name = str(i)+".dat" if path.name.startswith("sensor") else path.name
                archive.write(path, "arbitrary/"+name)
        code, out = cli("inspect", z, "--full")
        self.assertEqual(code, 0)
        self.assertIn("L1:1", out["tracks"])
        self.assertEqual(out["summary"]["holes"], 2)

    def test_zip_unsafe_path(self):
        z = self.root/"bad.zip"
        with ZipFile(z, "w") as archive:
            archive.writestr("../out.csv", "ambiguous")
        self.assertEqual(cli("inspect", z)[0], 2)

    def test_conventional_extensions_without_x2(self):
        for path in self.base.glob("sensor.*"):
            value = path.read_text(encoding="ascii")
            path.write_text(re.sub(r"%T[^%]*%", "", value), encoding="ascii")
        self.assertEqual(self.inspect()["status"], "pass")

    def test_six_layer_stack(self):
        p = build(self.root/"new", "quartz")
        edit(p/"plot-gbl.gbr", "L4,Bot", "L6,Bot")
        src = (p/"plot-g3.gbr").read_text(encoding="ascii")
        for n in (4, 5):
            (p/f"more{n}.gbr").write_text(src.replace("L3,", f"L{n},"), encoding="ascii")
        out = self.inspect(p)
        self.assertEqual((out["status"], out["summary"]["layers"]), ("pass", 6))

    def test_stack_gap(self):
        p = build(self.root/"new", "quartz")
        (p/"plot-g2.gbr").unlink()
        self.assertIn("INCOMPLETE_STACK", codes(self.inspect(p)))

    def test_wrong_bottom(self):
        edit(self.base/"sensor.GBL", "L2,Bot", "L2,Inr")
        self.assertIn("STACK_MISMATCH", codes(self.inspect()))

    def test_no_netlist(self):
        p = build(self.root/"new", "quartz")
        (p/"Protel2.net").unlink()
        self.assertIn("NO_NETLIST", codes(self.inspect(p)))

    def test_no_drill(self):
        (self.base/"PTH.drl").unlink()
        self.assertIn("NO_DRILL", codes(self.inspect()))

    def test_no_drill_no_false_cuts(self):
        board = build(self.root/"four","quartz")
        (board/"PTH.drl").unlink()
        report = self.inspect(board)
        self.assertEqual((report["status"],codes(report)), ("unknown",{"NO_DRILL"}))

    def test_bad_drill_keeps_silk(self):
        p = build(self.root/"bad","reed","silk")
        edit(p/"PTH.drl","M30","M32")
        report = self.inspect(p)
        self.assertTrue({"SILK_PASTE","SILK_MASK","DRILL_UNKNOWN"} <= codes(report))
        self.assertFalse({"OPEN","SHORT","REFERENCE_GAP","RETURN_VIA"} & codes(report))

    def test_unmarked_plating(self):
        (self.base/"PTH.drl").rename(self.base/"holes.drl")
        report = self.inspect()
        self.assertEqual(report["status"],"unknown")
        self.assertIn("PLATING_UNKNOWN",codes(report))

    def test_drill_filename_substrings(self):
        for name in ("depth.xln","trivial.xln","via-project.drl","via.drl","alphaNPTH.drl","mach.xln"):
            with self.subTest(name=name):
                self.assertEqual(role(name,"M48\n%\nM30"),"drill")

    def test_excellon_comments_are_not_markers(self):
        text = ";Test PTH via and NPTH plated holes\nM48\n;foo=plated\n%\n;TYPE=PLATED\nM30"
        self.assertEqual(role("depth.xln",text),"drill")

    def test_excellon_explicit_plating(self):
        for name, header, expected in (("Drill_PTH_Through_Via.DRL","","PTH"),
                                       ("board-NPTH.drl","","NPTH"),
                                       ("unplated.drl","","NPTH"),
                                       ("non-plated.xln","","NPTH"),
                                       ("not plated.xln","","NPTH"),
                                       ("board_non_plated.xln","","NPTH"),
                                       ("plated.xln","","PTH"),
                                       ("board.drl",";TYPE=NON_PLATED","NPTH"),
                                       ("mach.xln",";TYPE=PLATED","PTH"),
                                       ("via.xln","; #@! TF.FileFunction,Plated,1,4,PTH","PTH")):
            with self.subTest(name=name):
                self.assertEqual(role(name,header+"\nM48\n%\nM30"),expected)

    def test_plating_conflict(self):
        for filename, header in (("part-PTH-NPTH.drl",""),("NPTH.drl",";TYPE=PLATED"),
                                 ("PTH.drl",";Layer: NPTH_Through"),("mach.xln",";TYPE=PLATED\n;TYPE=NON_PLATED"),
                                 ("PTH.drl","; #@! TF.FileFunction,NonPlated,1,2,NPTH")):
            with self.subTest(filename=filename):
                self.assertEqual(role(filename,header+"\nM48\n%\nM30"),"drill")

    def test_ambiguous_drill_via_cli(self):
        (self.base/"PTH.drl").rename(self.base/"trivial.xln")
        code, report = cli("inspect", self.base)
        self.assertEqual((code,report["status"]),(1,"unknown"))
        self.assertIn("PLATING_UNKNOWN",codes(report))

    def test_truncated_drill_plus_good_file(self):
        (self.base/"NPTH.drl").write_bytes(b"M48\nMETRIC,TZ\nT1C0.45")
        report = self.inspect()
        self.assertEqual(report["status"],"unknown")
        self.assertNotIn("connected_components",report["summary"])

    def test_origin_and_center(self):
        board = discover(EXAMPLES/"M4/native")
        self.assertNotEqual(board.pnp["D1"][0],board.poses["D1"][0])
        self.assertNotIn("PNP_POSITION",codes(inspect(board)))

    def test_wrong_origin_with_correct_center(self):
        board = discover(EXAMPLES/"M4/native")
        board.refs["U2"]["pnp"]["refx"] = "300mm"
        self.assertIn("PNP_POSITION",codes(inspect(board)))

    def test_clear_stroke_lock(self):
        a = discover(self.base)
        edit(self.base/"sensor.GTL","M02*","%LPC*%D13*X8000000Y6000000D03*M02*")
        b = discover(self.base)
        self.assertEqual(a.tracks,b.tracks)
        self.assertIn("LOCK_TRACK",codes(guard(a,b,{"tracks":["L1:1"]})))

    def test_bore_stroke_lock(self):
        a = discover(self.base)
        (self.base/"NPTH.drl").write_bytes(b"M48\nMETRIC,TZ\nT1C0.4\n%\nT1\nX8.0Y6.0\nM30")
        self.assertIn("LOCK_TRACK",codes(guard(a,discover(self.base),{"tracks":["L1:1"]})))

    def test_ambiguous_allow(self):
        board = discover(self.base)
        board.refs["L1"] = board.refs.pop("LS7")
        with self.assertRaises(ValueError):
            guard(board,discover(self.base),{"allow":["L1"]})

    def test_no_mask(self):
        (self.base/"sensor.GBS").unlink()
        self.assertEqual(self.inspect()["status"], "unknown")

    def test_no_bom(self):
        (self.base/"BOM.csv").unlink()
        self.assertIn("NO_BOM", codes(self.inspect()))

    def test_no_pnp(self):
        (self.base/"PnP.csv").unlink()
        self.assertIn("NO_PNP", codes(self.inspect()))

    def test_missing_pnp_row(self):
        p = self.base/"PnP.csv"
        p.write_bytes(b"\n".join(p.read_bytes().splitlines()[:-1]))
        self.assertIn("PNP_MISMATCH", codes(self.inspect()))

    def test_misplaced(self):
        edit(self.base/"PnP.csv", "LS7,4.0,", "LS7,14.0,")
        self.assertIn("PNP_POSITION", codes(self.inspect()))

    def test_wrong_side(self):
        edit(self.base/"PnP.csv", "Bottom", "Top")
        self.assertIn("PNP_SIDE", codes(self.inspect()))

    def test_dnp_literal(self):
        edit(self.base/"BOM.csv", "RN8,1,", "RN8,DNP,")
        self.assertEqual(self.inspect()["status"], "pass")

    def test_duplicate_bom(self):
        edit(self.base/"BOM.csv", "RN8,", "LS7,")
        self.assertIn("READ_ERROR", codes(self.inspect()))

    def test_paste_bottom_missing(self):
        edit(self.base/"sensor.GBP", "X26000000Y6000000D03*", "")
        self.assertIn("PASTE_MISSING", codes(self.inspect()))

    def test_paste_extra_stray(self):
        edit(self.base/"sensor.GTP", "M02*", "D14*X7000000Y13000000D03*M02*")
        self.assertIn("PASTE_EXTRA", codes(self.inspect()))

    def test_paste_shared(self):
        edit(self.base/"sensor.GBP", "0.90", "3.10")
        self.assertIn("PASTE_SHARED", codes(self.inspect()))

    def test_signal_cut_by_nonplated_hole(self):
        (self.base/"npth.drl").write_bytes(b"M48\nMETRIC,TZ\nT1C0.5\n%\nT1\nX6.0Y6.0\nM30")
        self.assertIn("OPEN", codes(self.inspect()))

    def test_ground_drill_missing(self):
        edit(self.base/"PTH.drl", "X15.000Y7.600", "")
        self.assertIn("RETURN_VIA", codes(self.inspect()))

    def test_reference_cut(self):
        p = build(self.root/"new", "quartz")
        edit(p/"plot-g2.gbr", "M02*", "%LPC*%D15*X14000000Y8000000D03*M02*")
        self.assertIn("REFERENCE_GAP", codes(self.inspect(p)))

    def test_minimum_clearance(self):
        edit(self.base/"sensor.GTL", "M02*", "D10*X7000000Y6000000D02*X7000000Y8650000D01*M02*")
        out = self.inspect()
        self.assertIn("CLEARANCE", codes(out))
        self.assertAlmostEqual(out["summary"]["clearance_mm"], .1, places=4)

    def test_edge_distance(self):
        edit(self.base/"sensor.GKO", "X0Y", "X3400000Y")
        self.assertIn("EDGE", codes(self.inspect()))

    def test_bad_format(self):
        edit(self.base/"sensor.GTL", "%MOMM*%", "")
        self.assertIn("READ_ERROR", codes(self.inspect()))

    def test_net_disagreement(self):
        edit(self.base/"Protel2.net", "REED_Q", "OTHER")
        self.assertIn("NET_MISMATCH", codes(self.inspect()))

    def test_comparison_fault(self):
        p = build(self.root/"child", "reed", "open")
        code, out = cli("compare", self.base, p, "--full")
        self.assertEqual((code, out["parent"]["status"], codes(out["child"])), (1, "pass", {"OPEN"}))
        self.assertIn("L1", out["summary"]["changes"]["other"])

    def test_guard_id(self):
        p = build(self.root/"child", "reed", "open")
        self.assertIn("LOCK_TRACK", codes(self.lock({"tracks":["L1:1"]}, p)))

    def test_guard_segment_reversed(self):
        spec = locks("reed")
        t = spec["tracks"][0]
        t["start"],t["end"] = t["end"],t["start"]
        self.assertEqual(self.lock(spec)["status"], "pass")

    def test_guard_unresolved(self):
        self.assertIn("LOCK_REF", codes(self.lock({"refs":["missing"]})))

    def test_guard_fixture_limit(self):
        p = build(self.root/"child", "reed", "lock")
        spec = {"contacts":[{"ref":"LS7","pin":"1","max_mm":1}]}
        self.assertEqual(self.lock(spec, p)["status"], "pass")

    def test_guard_whitelist(self):
        parent = discover(self.base)
        edit(self.base/"BOM.csv","LS7,0,Coupler","LS7,0,Updated")
        self.assertEqual(guard(parent, discover(self.base), {"allow":["LS7"]})["status"], "pass")
        self.assertIn("UNAUTHORIZED", codes(guard(parent, discover(self.base), {"allow":["PX2"]})))

    def test_guard_bad_contract(self):
        with self.assertRaises(ValueError):
            self.lock({"allow":[], "lockz":[]})

    def test_guard_missing_parameter(self):
        self.assertEqual(cli("guard", self.base, self.base)[0], 2)

    def test_native_project_index(self):
        project = EXAMPLES/"AD/native/project"
        board = discover(project/"project.eprj3")
        self.assertEqual((len(board.stack),len(board.poses),len(board.pads)), (4,21,53))
        self.assertEqual(guard(board, discover(project), {"allow":[]})["status"], "pass")

    def test_native_no_cam(self):
        p = EXAMPLES/"A/native/project"
        code, out = cli("inspect", p)
        self.assertEqual((code,out["status"],codes(out)), (1,"unknown",{"NO_CAM"}))

    def test_native_journal(self):
        p = EXAMPLES/"AD/native/project"
        parent = discover(p)
        line = next(iter(parent.tracks))
        child = self.root/"alternate.epcb2"
        raw = next((p/"pcb").glob("*.epcb2")).read_bytes()
        header = {"type":"LINE", "id":line, "ticket":99999999}
        child.write_bytes(raw+b"\n"+json.dumps(header).encode()+b"|||\n")
        code, out = cli("compare", p, child)
        self.assertEqual((code,out["summary"]["changes"]["tracks"]), (1,[line]))
        self.assertIn("LOCK_TRACK", codes(guard(parent, discover(child), {"tracks":[line]})))

    def test_jlc_netlist(self):
        raw = (EXAMPLES/"A/native/JLCEDA.net").read_text(encoding="utf-8-sig")
        self.assertEqual(dict(nets(raw))[("U1","1")], "SCL")

    def test_probe_export(self):
        b = discover(EXAMPLES/"AD/native/gerber.zip")
        self.assertEqual((b.depth,len(b.pads),len(b.holes)), (4,53,27))

    def test_plot_aliases(self):
        self.assertEqual([role(n, "") for n in ("a-F_Cu.gbr","a-B_Paste.gbr","a-Edge_Cuts.gbr",
                                               "Gerber_InnerLayer1.G1")], ["T","pasteB","edge","L2"])

    def test_inch_gerber(self):
        plot = gerber("%FSLAX24Y24*%%MOIN*%%ADD10C,0.1*%D10*X10000Y0D03*M02*")
        self.assertAlmostEqual(plot.image.centroid.x,25.4)

    def test_modal_arcs(self):
        plot = gerber("%FSLAX24Y24*%%MOMM*%%ADD10C,0.2*%D10*G75*X10000Y0D02*G03X0Y10000I-10000J0D01*M02*")
        self.assertGreater(len(plot.lines[0][0]),10)

    def test_excellon_format(self):
        rows = list(excellon("M48\n;FILE_FORMAT=2:4\nINCH,TZ\nT01C0.010\n%\nT01\nX10000Y5000\nM30", True))
        self.assertEqual(rows[0][0],(25.4,12.7))

    def test_slot(self):
        row, = excellon("M48\nMETRIC,TZ\nT01C0.45\n%\nT01\nX1.2Y3.4G85X2.2Y3.4\nM30",False)
        self.assertEqual(row, ((1.2,3.4),(2.2,3.4),.45,False))


def fault_case(board, fault, expected):
    def exercise(self):
        path = build(self.root/"fault", board, fault)
        if fault == "lock":
            spec = self.root/"locks.json"
            spec.write_text(json.dumps(locks(board)), encoding="utf8")
            parent = build(self.root/"parent", board)
            code, out = cli("guard",parent,path,"--locks",spec)
            self.assertTrue(out["summary"]["old_fixture_disabled"])
        else:
            code, out = cli("inspect",path)
        self.assertEqual((code,codes(out)), (1,expected))
    return exercise


for board in ("reed","quartz"):
    for fault, expected in {"lock":{"LOCK_TRACK","LOCK_REF","UNAUTHORIZED","FIXTURE_DISABLED"},
                            "open":{"OPEN"}, "short":{"SHORT"}, "return":{"RETURN_VIA"},
                            "silk":{"SILK_PASTE","SILK_MASK"}, "paste":{"PASTE_EXTRA"}}.items():
        setattr(GeneralTests, "test_"+board+"_"+fault, fault_case(board,fault,expected))

