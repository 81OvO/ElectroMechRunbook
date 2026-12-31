"""Independent expected dimensions for the offline enclosure examples."""

from contextlib import redirect_stdout
from io import StringIO
import json
from math import hypot, sqrt
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from xml.etree import ElementTree

import emr
import mech
from mech_native import extract

EX = Path(__file__).resolve().parents[1]/"examples"
BASE = EX/"mech"


def read(stem):
    return json.loads((BASE/(stem+".json")).read_text(encoding="utf8"))


def cli(*args):
    out = StringIO()
    with redirect_stdout(out):
        code = emr.main(list(map(str,args)))
    return code, json.loads(out.getvalue())


class MechTests(unittest.TestCase):
    def setUp(self):
        self.board, self.case = read("layout"), read("case")
        self.port, self.cap, self.coil, self.resistor = self.board["components"]
        self.window = self.case["openings"][0]
        self.post = self.case["posts"][0]

    def data(self):
        return mech.evaluate(self.board, self.case, {}, [])

    def rule(self, code, ref):
        return next(r for r in self.data()["rules"] if (r["code"],r["ref"]) == (code,ref))

    def gap(self, code, ref, expected):
        row = self.rule(code,ref)
        self.assertEqual(row["status"], "error" if expected < 0 else "pass")
        self.assertAlmostEqual(row["metrics"]["clearance"],expected,places=6)
        self.assertAlmostEqual(row["metrics"]["intrusion"],max(0,-expected),places=6)

    def test_normal(self):
        report = self.data()
        self.assertEqual(report["status"], "pass")
        self.assertFalse(report["release"])
        self.assertEqual(report["issues"], [])

    def test_shifted_port(self):
        self.board = read("port")
        self.gap("OPENING","J1",-.75)
        self.assertEqual(self.rule("OPENING","J1")["metrics"]["offset"],2.25)

    def test_shifted_plug(self):
        self.board = read("port")
        self.gap("PLUG","J1",.5-hypot(1.75,.1))

    def test_diagonal_offset(self):
        self.port["x"] += .6
        self.window["z"] += .8
        m = self.rule("OPENING","J1")["metrics"]
        self.assertEqual([m["du"],m["dv"],m["offset"]],[.6,-.8,1])

    def test_round_opening(self):
        self.window.update(w=8,h=6,radius=2)
        self.gap("OPENING","J1",2-sqrt(2))

    def test_round_plug(self):
        self.window.update(w=8,h=6,radius=2,plug=dict(w=6,h=4,radius=.5,reach=4))
        self.gap("PLUG","J1",1.5-sqrt(.5))

    def test_tight_corner(self):
        self.window.update(w=6,h=4,radius=.5)
        self.gap("OPENING","J1",.5-sqrt(.5))

    def test_center_tolerance_only(self):
        self.port["x"] += .11
        self.window.update(tolerance=.1)
        self.gap("ALIGN","J1",-.01)
        self.gap("OPENING","J1",.9)

    def test_no_reach(self):
        del self.window["plug"]["reach"]
        self.assertEqual(self.rule("REACH","J1")["status"],"warn")

    def test_no_plug(self):
        del self.window["plug"]
        self.assertEqual(self.rule("PLUG","J1")["status"],"warn")

    def test_wall_depth(self):
        self.case["wall"] = 2.01
        self.gap("REACH","J1",-.01)

    def test_reversed(self):
        self.port["angle"] = 180
        self.assertEqual(self.rule("FACING","J1")["status"],"error")

    def test_disconnected(self):
        self.port["y"] = -4
        self.gap("CONTACT","J1",-2)

    def test_east(self):
        self.port.update(x=39,y=12,angle=90)
        self.window.update(wall="east",u=12)
        self.assertEqual(self.data()["status"],"pass")

    def test_west_bottom(self):
        self.port.update(x=1,y=12,angle=90,side="bottom",height=2)
        self.window.update(wall="west",u=12,z=-2.6,h=3,plug=dict(w=7,h=2,reach=3))
        self.assertEqual(self.data()["status"],"pass")

    def test_north(self):
        self.port.update(x=20,y=23,angle=180)
        self.window.update(wall="north")
        self.gap("REACH","J1",.5)

    def lid_port(self, side="top"):
        del self.port["facing"]
        del self.window["z"]
        self.window.update(wall=side,v=6,w=6,h=6,radius=2,plug=dict(w=2,h=2,reach=8))
        self.port.update(y=6,angle=45,side=side,height=2)

    def test_rotated_lid(self):
        self.lid_port()
        self.gap("OPENING","J1",2-hypot(2*sqrt(2)-1,sqrt(2)-1))

    def test_bottom_aperture_reach(self):
        self.lid_port("bottom")
        self.gap("REACH","J1",5.5)

    def test_vertical_with_horizontal_facing(self):
        self.lid_port()
        self.port["facing"] = 0
        self.assertRaises(ValueError,self.data)

    def test_vertical_plug_blocked(self):
        self.lid_port()
        self.cap.update(x=22,y=6)
        self.assertEqual(self.rule("SWEEP","J1")["status"],"error")

    def test_vertical_short_obstacle(self):
        self.lid_port()
        self.cap.update(x=22,y=6,height=1)
        self.assertEqual(self.data()["status"],"pass")

    def test_side_plug_hits_board(self):
        self.port.update(y=1.01)
        self.assertIn("板边",self.rule("SWEEP","J1")["message"])

    def test_side_plug_hits_component(self):
        self.port.update(y=7)
        self.window["plug"].update(reach=10,h=4)
        self.cap.update(x=20,y=3)
        self.assertIn("C1",self.rule("SWEEP","J1")["message"])

    def test_side_plug_misses_round_corner(self):
        self.port.update(y=7)
        self.window["plug"].update(reach=10,h=4,radius=2)
        self.cap.update(x=23.4,y=3,w=.4,d=.4,radius=.2,height=.3)
        self.assertEqual(self.data()["status"],"pass")

    def test_tall_capacitor(self):
        self.board = read("lid")
        self.gap("HEIGHT","C1",-1.25)
        self.assertEqual(self.rule("HEIGHT","C1")["metrics"]["allowed"],7.8)

    def test_bottom_inductor(self):
        self.board = read("lid")
        self.gap("HEIGHT","L1",-.62)

    def test_local_allowance(self):
        self.coil.update(allowance=.61)
        self.gap("HEIGHT","L1",-.01)

    def test_touch_lid(self):
        self.cap["height"] = 7.8
        self.gap("HEIGHT","C1",0)

    def test_unknown_height_keeps_xy(self):
        del self.cap["height"]
        self.assertEqual(self.rule("HEIGHT","C1")["status"],"warn")
        self.gap("KEEPOUT","C1",4.2)

    def test_unknown_angle_keeps_z(self):
        del self.cap["angle"]
        self.assertEqual(self.rule("ENVELOPE","C1")["status"],"warn")
        self.gap("HEIGHT","C1",.5)

    def test_unknown_side(self):
        del self.coil["side"]
        self.assertEqual(self.rule("HEIGHT","L1")["status"],"warn")

    def test_hole_change(self):
        self.board = read("hole")
        self.gap("MOUNT","H1",-.8)
        self.assertEqual(self.rule("MOUNT","H1")["metrics"]["offset"],1)

    def test_mount_bolt(self):
        self.case = read("mount")
        self.gap("MOUNT","H1",-1.5)

    def test_flange_corner(self):
        self.case = read("mount")
        self.gap("KEEPOUT","R1",hypot(2,.3)-2.8)

    def test_pad_corner(self):
        self.case = read("mount")
        self.gap("KEEPOUT","R1.1",hypot(1.7,.3)-2.8)

    def test_polygon_corner(self):
        self.case = read("mount")
        self.gap("KEEPOUT","GND1",hypot(1.8,1.2)-2.8)

    def test_polygon_contains_post(self):
        self.board["copper"] = [dict(id="zone",polygon=[[1,1],[9,1],[9,9],[1,9]])]
        self.gap("KEEPOUT","zone",-5.8)

    def test_concave_copper(self):
        self.board["copper"] = [dict(id="L",polygon=[[0,0],[8,0],[8,1],[1,1],[1,9],[0,9]])]
        self.gap("KEEPOUT","L",.2)

    def test_round_pad(self):
        self.board["pads"] = [dict(id="P",x=7.79,y=4,diameter=2)]
        self.gap("KEEPOUT","P",-.01)

    def test_rotated_component(self):
        self.resistor.update(x=4+1.9*sqrt(2),y=4+1.9*sqrt(2),angle=45)
        self.gap("KEEPOUT","R1",0)

    def test_post_dominates_flange(self):
        self.post.update(diameter=6.6)
        self.gap("KEEPOUT","R1",-.1)

    def test_bad_shaft(self):
        self.post.update(diameter=1,flange=2)
        self.assertEqual(self.rule("SHAFT","H1")["status"],"error")

    def test_overlapping_bores(self):
        self.board["holes"].append(dict(self.board["holes"][0],id="H2"))
        self.gap("BORE","H2",-3.4)

    def test_overlapping_posts(self):
        self.board["holes"].append(dict(self.board["holes"][0],id="H2",x=8))
        self.case["posts"].append(dict(self.post,hole="H2",x=8))
        self.gap("POST_OVERLAP","H2",-1)

    def test_missing_post(self):
        self.case["posts"] = []
        self.assertEqual(self.rule("MOUNT","H1")["status"],"warn")

    def test_missing_copper(self):
        del self.board["copper"]
        self.assertEqual(self.rule("COVERAGE","copper")["status"],"warn")

    def test_edge(self):
        self.board["holes"][0]["x"] = 1.69
        self.gap("EDGE","H1",-.01)

    def test_outline(self):
        self.case["cavity"][0] = .02
        self.gap("OUTLINE","PCB",-.02)

    def test_self_crossing(self):
        self.board["outline"] = [[0,0],[10,0],[0,9],[9,10]]
        self.assertRaises(ValueError,self.data)

    def test_unknown_key(self):
        self.window["raduis"] = 1
        self.assertRaises(ValueError,self.data)

    def test_duplicate_ref(self):
        self.coil["ref"] = "C1"
        self.assertRaises(ValueError,self.data)

    def test_boolean_size(self):
        self.port["w"] = True
        self.assertRaises(ValueError,self.data)

    def test_invalid_radius(self):
        self.window["radius"] = 4
        self.assertRaises(ValueError,self.data)

    def test_missing_target(self):
        self.post["hole"] = "H2"
        self.assertRaises(ValueError,self.data)

    def test_invalid_numeric(self):
        self.cap["height"] = float("nan")
        self.assertRaises(ValueError,self.data)

    def test_duplicate_json_key(self):
        self.assertRaises(ValueError,mech.loads,'{"wall":1,"wall":0}')

    def test_html_in_ref(self):
        self.cap["ref"] = "<script>"
        self.assertRaises(ValueError,self.data)


class OfflineTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)
        self.case = self.path/"shell.json"
        self.project = EX/"M/native/project/project.eprj3"
        self.enc = dict(cavity=[-1,-1,30,26],wall=1.5,top=6,bottom=4,allowance=.2,
                        openings=[],posts=[],thickness=1.6)
        self.case.write_text(json.dumps(self.enc),encoding="utf8")

    def check(self):
        return cli("check",EX/"plans/M.json","--project",self.project,"--mech",self.case)

    def report(self, data):
        file = self.path/"model.json"
        file.write_text(json.dumps(data),encoding="utf8")
        return cli("report","--mech",file,"--output",self.path/"review.html")

    def test_native_folder(self):
        result = mech.run(self.project.parent,self.case)
        self.assertEqual(result["status"],"warn")
        self.assertIn("pcb",result["sha256"])

    def test_blueprint_npth(self):
        board = mech.run(EX/"blueprints/results/A/native/project",self.case)["model"]["board"]
        self.assertEqual([row["id"] for row in board["holes"]],["H1","H2"])
        self.assertAlmostEqual(board["holes"][1]["x"],23,places=4)
        self.assertTrue(board["copper"] and board["pads"])

    def test_native_inner_layers(self):
        d = mech.run(EX/"M4/native/project",self.case)
        self.assertTrue(d["model"]["board"]["copper"])

    def test_native_offset(self):
        self.enc["parts"] = {"R1":dict(w=2,d=1,height=1,offset=[1,0])}
        self.case.write_text(json.dumps(self.enc),encoding="utf8")
        d = mech.run(EX/"A/native/project",self.case)
        r = next(p for p in d["model"]["board"]["components"] if p["ref"]=="R1")
        self.assertAlmostEqual(r["x"],4.4,places=4)

    def test_native_pose_override_rejected(self):
        self.enc["parts"] = {"R1":dict(x=42)}
        self.case.write_text(json.dumps(self.enc),encoding="utf8")
        self.assertRaises(ValueError,mech.run,self.project,self.case)

    def test_footprint_records(self):
        lines = []
        def record(kind, **data):
            lines.append(json.dumps(dict(type=kind,id=str(len(lines))))+"||"+json.dumps(data)+"|")
        record("DOCHEAD",docType="FOOTPRINT",uuid="F")
        record("PAD",centerX=0,centerY=100,plated=False,hole=dict(holeType="ROUND",width=55,height=55))
        record("LINE",layerId=1,startX=0,startY=0,endX=100,endY=0,width=10)
        record("VIA",centerX=0,centerY=0)
        record("DOCHEAD",docType="PCB",uuid="P")
        record("POLY",layerId=11,path=["R",0,1000,1000,1000,0,0])
        record("COMPONENT",x=300,y=300,angle=90,layerId=2,attrs=dict(Footprint="F",Designator="T1"))
        notes = []
        b = extract(Path("sample.epcb2"),"\n".join(lines).encode(),self.enc,{},notes)
        self.assertAlmostEqual(b["holes"][0]["x"],10.16)
        self.assertAlmostEqual(b["copper"][0]["y"],8.89)
        self.assertTrue(notes)
        self.assertFalse(b["pads"])

    def test_check_warn(self):
        code, d = self.check()
        self.assertEqual((code,d["检查结果"],d["板图对账"]["判定"]),(0,"警告","通过"))

    def test_check_error(self):
        self.enc["parts"] = {"C1":dict(w=1,d=1,height=10)}
        self.case.write_text(json.dumps(self.enc),encoding="utf8")
        code,d = self.check()
        self.assertEqual((code,d["mech"]["status"],d["板图对账"]["判定"]),(1,"error","通过"))

    def test_check_keeps_reconciliation(self):
        self.case.write_text("{}",encoding="utf8")
        code,d = self.check()
        self.assertEqual((code,d["板图对账"]["判定"]),(2,"通过"))

    def test_check_requires_project(self):
        code,_ = cli("check","anything","--pcb","ignored","--mech",self.case)
        self.assertEqual(code,2)

    def test_standalone_svg(self):
        file = self.path/"drawing.svg"
        code,d = cli("mech",BASE/"port.json","--enclosure",BASE/"case.json","--svg",file)
        self.assertEqual(code,1)
        self.assertEqual(mech.report_svg(d),file.read_text(encoding="utf8"))
        svg = ElementTree.parse(file)
        self.assertIn("2.25","".join(svg.getroot().itertext()))

    def test_exclusive_create(self):
        svg = self.path/"saved.svg"
        svg.write_bytes(b"old")
        code,_ = cli("mech",BASE/"layout.json","--enclosure",BASE/"case.json","--svg",svg)
        self.assertEqual((code,svg.read_bytes()),(2,b"old"))

    def test_report_error(self):
        d = mech.run(BASE/"lid.json",BASE/"case.json")
        code,r = self.report(d)
        self.assertEqual((code,r["局部结论"]["mech"]),(1,"未通过"))
        html = (self.path/"review.html").read_text(encoding="utf8")
        self.assertIn("9.05",html)
        self.assertIn("<svg",html)
        self.assertNotIn("<script",html)

    def test_report_rejects_forged_markup(self):
        d = mech.run(BASE/"layout.json",BASE/"case.json")
        d["svg"] = "<svg onload='bad()'/>"
        self.assertEqual(self.report(d)[0],2)

    def test_report_rejects_changed_metrics(self):
        d = mech.run(BASE/"port.json",BASE/"case.json")
        d["rules"][0]["metrics"]["clearance"] = 123
        self.assertEqual(self.report(d)[0],2)

    def test_report_rejects_changed_model(self):
        d = mech.run(BASE/"layout.json",BASE/"case.json")
        d["model"]["board"]["components"][0]["height"] = 10
        self.assertEqual(self.report(d)[0],2)

    def test_report_rejects_release(self):
        d = mech.run(BASE/"layout.json",BASE/"case.json")
        d["release"] = True
        self.assertEqual(self.report(d)[0],2)

    def test_mech_report_counts_figure(self):
        d = mech.run(BASE/"layout.json",BASE/"case.json")
        code,r = self.report(d)
        self.assertEqual(code,0)
        self.assertEqual(len(r["未提供"]),6)
        self.assertEqual(r["图数"],1)
        self.assertNotIn("mech",r["未提供"])


if __name__ == "__main__":
    unittest.main()
