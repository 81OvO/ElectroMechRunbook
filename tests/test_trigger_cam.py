"""Real post-drill geometry, cross-revision deltas and in-memory failure injections."""
from copy import deepcopy
from pathlib import Path
import unittest
from zipfile import ZipFile

import shapely as sh

from emrgeo.review import _run, compare
from emrgeo.trigger import plane_operations, references
from trigger import WINDOWS

EX = Path(__file__).resolve().parents[1]/"examples"


def spec(case):
    return EX/case/"inspect.json"


class TriggerGeometry(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report,cls.ctx = _run(spec("AP"),True)
        cls.control = _run(spec("AU"),True)[0]
        cls.delta = compare(spec("AM"),spec("AD"),full=True)
        with ZipFile(cls.ctx["archive"]) as z:
            cls.plane = z.read("Gerber_InnerLayer1.G1").decode("utf-8-sig")

    def test_postdrill(self):
        cam = self.ctx["cam"]
        self.assertTrue(cam["post_drill"])
        self.assertEqual(cam["mode"],"raw")
        self.assertFalse(cam["plates_inferred_from_board"] or cam["additional_model_copper"])
        self.assertEqual({p["layer"] for p in cam["fills"]},{1,2,3,4})

    def test_connectivity(self):
        self.assertEqual(self.report["status"],"pass")
        metal=self.report["stages"]["metal"]["summary"]
        for key in ("opens","shorts","orphan_holes","incomplete_walls","near_overlaps","exact_overlaps"):
            self.assertEqual(metal[key],0,key)
        self.assertEqual(metal["drills"],27)

    def test_ink(self):
        for d in (self.report,self.delta["before"],self.delta["after"]):
            asm=d["stages"]["assembly"]["summary"]
            self.assertEqual(asm["silk_mask_windows"],0)
            self.assertEqual(asm["silk_paste_windows"],0)
            self.assertGreater(asm["silk_top_operations"],0)

    def test_reference_coverage(self):
        signals=self.report["stages"]["signals"]
        self.assertEqual(signals["summary"]["projection_checks"],32)
        self.assertEqual(signals["summary"]["missing_area_mm2"],0)
        self.assertEqual({(q["layer"],q["reference"]) for q in signals["coverage"]},{(1,2),(4,3)})

    def test_real_ground_bridges(self):
        rows=self.report["stages"]["signals"]["returns"]
        self.assertEqual({(q["end"],q["layer"]) for q in rows},{("N",2),("N",3),("S",2),("S",3)})
        for row in rows:
            self.assertTrue(row["connected"])
            self.assertEqual((row["bridge_width_mm"],row["pitch_mm"]),(.2,1))
            self.assertAlmostEqual(row["clearance_radius_mm"],.55654,4)

    def test_decoupling(self):
        loops=self.report["stages"]["signals"]["decoupling"]
        self.assertEqual(len(loops),2)
        for row in loops:
            self.assertTrue(row["continuous"])
            self.assertAlmostEqual(row["supply_mm"],1.532376,5)
            self.assertAlmostEqual(row["return_mm"],4.707472,5)
            self.assertAlmostEqual(row["total_mm"],6.239847,5)

    def test_stale_copper_rejected(self):
        ctx=deepcopy(self.ctx)
        ctx["cam"]["archive_sha256"]="0"*64
        with self.assertRaises(ValueError):
            references(ctx)

    def test_reference_cut_rejected(self):
        ctx=deepcopy(self.ctx)
        plane=next(p for p in ctx["cam"]["fills"] if p["layer"]==3 and p["net"]=="GND")
        plane["holes"].append(list(sh.box(26.8,23.9,27.2,24.1).exterior.coords)[:-1])
        result=references(ctx)
        self.assertEqual(result["status"],"fail")
        self.assertTrue({"TRIGGER_REFERENCE","TRIGGER_CROSS"}<={x["code"] for x in result["findings"]})

    def test_ground_return_cut_rejected(self):
        ctx=deepcopy(self.ctx)
        plane=next(p for p in ctx["cam"]["fills"] if p["layer"]==2 and p["net"]=="GND")
        plane["holes"].append(list(sh.box(26.3,34.86,26.35,35.14).exterior.coords)[:-1])
        self.assertIn("TRIGGER_RETURN",{x["code"] for x in references(ctx)["findings"]})

    def test_decoupling_cut_rejected(self):
        ctx=deepcopy(self.ctx)
        plane=next(p for p in ctx["cam"]["fills"] if p["layer"]==2 and p["net"]=="GND")
        plane["holes"].append(list(sh.box(9.39,25.4,9.61,25.5).exterior.coords)[:-1])
        self.assertIn("TRIGGER_DECOUPLE",{x["code"] for x in references(ctx)["findings"]})

    def test_stroked_perimeter(self):
        rows=plane_operations(self.plane,"InnerLayer1",2,self.ctx["board"])
        rims=[r["geom"] for r in rows if r["kind"]=="plane_stroke"]
        self.assertEqual(len(rims),8)
        self.assertAlmostEqual(sh.union_all(rims).bounds[0],.5,6)

    def test_missing_arc(self):
        text=self.plane.replace("G03X2765814Y1100000I65814J0D01*","")
        with self.assertRaises(ValueError):
            plane_operations(text,"InnerLayer1",2,self.ctx["board"])

    def test_reversed_arc(self):
        with self.assertRaises(ValueError):
            plane_operations(self.plane.replace("G03X","G02X",1),"InnerLayer1",2,self.ctx["board"])

    def test_arc_offset(self):
        with self.assertRaises(ValueError):
            plane_operations(self.plane.replace("I65814","I65813",1),"InnerLayer1",2,self.ctx["board"])

    def test_wrong_aperture(self):
        with self.assertRaises(ValueError):
            plane_operations(self.plane.replace("C,0.2032","C,0.3"),"InnerLayer1",2,self.ctx["board"])

    def test_population_delta(self):
        self.assertEqual(self.delta["status"],"pass")
        self.assertEqual(self.delta["relation"],"direct")
        self.assertEqual(set(self.delta["changes"]["components"]["updated"]),{"R5","HL1"})
        change=self.delta["changes"]["manufacturing"]
        self.assertEqual(change["paste_removed"],WINDOWS)
        self.assertFalse(change["paste_added"])

    def test_no_cam_drift(self):
        change=self.delta["changes"]["manufacturing"]
        self.assertTrue(change["same_track_geometry"] and change["drills"]["same"])
        self.assertEqual(len(change["layers"]),10)
        for name,entry in change["layers"].items():
            if name=="paste_T":
                self.assertEqual(entry["before_count"]-entry["after_count"],4)
                self.assertGreater(entry["xor_mm2"],0)
            else:
                self.assertTrue(entry["same_operations"] and entry["same_area_shape"],name)
                self.assertEqual(entry["xor_mm2"],0)

    def test_wrong_parent_rejected(self):
        r=compare(spec("AP"),spec("AD"))
        self.assertFalse(r["comparable"])
        self.assertIn("direct_parent",r["incomparable_fields"])

    def test_unmasked_control_false_positive_prevention(self):
        c=self.control
        self.assertEqual(c["status"],"fail")
        self.assertEqual(c["stages"]["metal"]["status"],"pass")
        self.assertEqual(c["stages"]["assembly"]["summary"]["dnp_paste_windows"],4)
        self.assertEqual({(x["ref"],x["windows"]) for x in c["issues"] if x["code"]=="DNP_PASTE"},
                         {("HL1",2),("R5",2)})

