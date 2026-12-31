"""Offline checks. No EDA or network, even when checking a rejected --run-eda."""
from contextlib import redirect_stdout
from importlib.util import find_spec
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch

import blueprint
import build_eda
import emr


EX = Path(__file__).resolve().parents[1]/"examples"/"blueprints"
REAL = EX/"results"
GEO = find_spec("shapely") and find_spec("numpy")


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def offline(*args):
    stream = StringIO()
    with patch("subprocess.run", side_effect=AssertionError("unexpected process")), redirect_stdout(stream):
        exit_code = emr.main(list(map(str, args)))
    return exit_code, json.loads(stream.getvalue())


class Blueprint(TestCase):
    def setUp(self):
        self.b = read(EX/"tap.json")
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)

    def test_cli(self):
        path = self.root/"new"
        code, result = offline("build", EX/"tap.json", "--out", path)
        self.assertEqual(code, 0)
        self.assertTrue(result["dry_run"])
        self.assertEqual(read(path/"preflight.json")["status"], "pass")
        self.assertEqual(read(path/"plan.json"), self.b)

    def test_four_layers(self):
        code, result = offline("build", EX/"duo.json", "--dry-run", "--out", self.root/"new")
        self.assertEqual((code, result["status"]), (0, "planned"))

    def test_cli_existing(self):
        self.assertEqual(offline("build", EX/"tap.json", "--out", self.root)[0], 2)

    def test_cli_duplicate(self):
        p = self.root/"repeat.json"
        p.write_text('{"layers":4,"layers":2}', encoding="utf8")
        self.assertIn("重复", offline("build", p, "--out", self.root/"new")[1]["原因"])

    def test_cli_exclusive(self):
        self.assertEqual(offline("build", EX/"tap.json", "--out", self.root/"new",
                                 "--dry-run", "--run-eda")[0], 2)

    def test_power_short_preflight(self):
        p = self.root/"power.json"
        self.b["parts"][0]["value"] = "0"
        self.b["parts"][0]["nets"] = {"1": "+5V", "2": "GND"}
        p.write_text(json.dumps(self.b), encoding="utf8")
        code, result = offline("build", p, "--run-eda", "--out", self.root/"new")
        self.assertEqual(code, 1)
        self.assertEqual(result["circuit"]["status"], "error")

    def test_different_board(self):
        self.b.update(size=[38,40], radius=2, zones={"east":[[2,2],[12,14]]})
        self.b["parts"][0]["zone"] = "east"
        self.assertEqual(blueprint.compile_board(self.b)["radius"], 2)

    def test_zone_reject(self):
        self.b["zones"] = {"left":[[0,0],[2,2]]}
        self.b["parts"][1]["zone"] = "left"
        self.assertRaises(ValueError, blueprint.compile_board, self.b)

    def test_rounded_hole(self):
        self.b.update(radius=9, holes=[[1,1,.5]])
        self.assertRaises(ValueError, blueprint.compile_board, self.b)

    def pads(self):
        c = self.b["parts"][0]
        del c["lcsc"]
        c["pads"] = {str(i): dict(offset=[x,.5], shape="RECT",size=[.5,.6])
                     for i,x in enumerate((-1,1), 1)}
        return c

    def test_standard_rotation(self):
        self.pads().update(angle=90, layer=2)
        lands = blueprint.fallback(blueprint.compile_board(self.b))
        self.assertFalse(lands["library"])
        self.assertEqual(lands["pads"][0]["at"], [8.5,5])

    def test_standard_missing(self):
        self.pads()["pads"].pop("2")
        self.assertRaises(ValueError, blueprint.compile_board, self.b)

    def test_standard_collision(self):
        c = self.pads()
        c["pads"]["1"] = c["pads"]["2"]
        self.assertRaises(ValueError, blueprint.compile_board, self.b)

    def test_standard_outside(self):
        self.pads()["pads"]["1"]["offset"] = [450,0]
        self.assertRaises(ValueError, blueprint.compile_board, self.b)

    def test_never_claim_geometry_as_library(self):
        self.pads()
        p = self.root/"standard.json"
        p.write_text(json.dumps(self.b), encoding="utf8")
        code, report = offline("build", p, "--out", self.root/"new", "--run-eda")
        self.assertEqual(code, 2)
        self.assertIn("真库", report["原因"])
        self.assertEqual(len(read(self.root/"new"/"fallback.json")["pads"]), 2)

    def test_zero_ratlines_incomplete(self):
        self.assertFalse(build_eda.strict(dict(schStrict=True,pcbStrict=True,schDrc=[],drc=[],
                                             ratlines={"hasMore":True,"total":0,"items":[]})))


def invalid(path, value):
    def check(self):
        row = self.b
        for k in path[:-1]:
            row = row[k]
        row[path[-1]] = value
        with self.assertRaises(ValueError):
            blueprint.compile_board(self.b)
    return check


for name, path, value in [
    ("layer_count", ["layers"], 6), ("radius", ["radius"], 11), ("zero_width", ["size",0], 0),
    ("boolean", ["size",1], True), ("nan", ["size",0], float("nan")),
    ("surplus", ["script"], "unknown"), ("out_hole", ["holes",0], [2,2,9]),
    ("duplicate_ref", ["parts",1,"ref"], "R1"), ("lcsc", ["parts",0,"lcsc"], "X2"),
    ("part_layer", ["parts",0,"layer"], 15), ("pin_name", ["parts",0,"nets"], {"":"GND"}),
    ("part_location", ["parts",0,"at"], [17,6]), ("no_parts", ["parts"], []),
    ("angle", ["parts",0,"angle"], 500), ("trace_width", ["tracks",0,"width"], -1),
    ("trace_net", ["tracks",0,"net"], "MISSING"), ("trace_id", ["tracks",1,"id"], "seg1"),
    ("trace_layer", ["tracks",0,"layer"], 16), ("zero_length", ["tracks",0,"end"], [7.247,6]),
    ("via", ["vias",0,"hole"], 1.5), ("via_missing", ["vias",0,"net"], "NC"),
    ("pour_width", ["pours",0,"width"], 0), ("pour_layer", ["pours",0,"layer"], 16),
    ("pour_inset", ["pours",0,"inset"], 10), ("lock_ref", ["locks","refs"], ["R99"]),
    ("lock_track", ["locks","tracks"], ["seg1","seg1"]),
]:
    setattr(Blueprint, "test_invalid_"+name, invalid(path, value))


@skipUnless(GEO, "requires geometry dependencies")
class Revision(TestCase):
    def setUp(self):
        from emrgeo.discovery import discover
        self.path = REAL/"A"/"native"/"project"
        self.parent = discover(self.path)
        self.spec = read(EX/"adjust.json")

    def test_preserve_locks(self):
        plan = blueprint.compile_revision(self.spec, self.parent)
        self.assertTrue(plan["locks"]["tracks"])
        self.assertIn("R1", plan["locks"]["refs"])
        self.assertNotIn("R4", plan["locks"]["refs"])

    def test_locked_line(self):
        track = next(k for k,v in self.parent.tracks.items() if v["source"]["locked"])
        self.spec["reroute"][track] = [[1,1],[2,2]]
        self.assertRaises(ValueError, blueprint.compile_revision, self.spec, self.parent)

    def test_reroute(self):
        track = next(k for k,v in self.parent.tracks.items() if not v["source"]["locked"])
        self.spec["reroute"][track] = [[4,4],[6,4]]
        self.assertIn(track, blueprint.compile_revision(self.spec, self.parent)["reroute"])

    def test_explicit_ref(self):
        self.spec["locks"]["refs"].append("R4")
        self.assertRaises(ValueError, blueprint.compile_revision, self.spec, self.parent)

    def test_auto_ref(self):
        self.spec["locks"]["refs"] = []
        self.spec["move"]["R1"] = [2,4]
        self.assertRaises(ValueError, blueprint.compile_revision, self.spec, self.parent)

    def test_moved_outside(self):
        self.spec["move"]["R4"] = [900,900]
        self.assertRaises(ValueError, blueprint.compile_revision, self.spec, self.parent)

    def test_moved_collision(self):
        self.spec["move"]["R4"] = [17,6]
        self.assertRaises(ValueError, blueprint.compile_revision, self.spec, self.parent)

    def test_shared_package(self):
        self.spec["dnp"] = ["R3"]
        self.assertRaises(ValueError, blueprint.compile_revision, self.spec, self.parent)

    def test_unknown(self):
        self.spec["move"]["Z9"] = [2,3]
        self.assertRaises(ValueError, blueprint.compile_revision, self.spec, self.parent)

    def test_bottom(self):
        self.spec["dnp"] = ["R2"]
        self.assertRaises(ValueError, blueprint.compile_revision, self.spec, self.parent)

    def test_output_under_input(self):
        self.assertEqual(offline("revise", self.path, "--spec", EX/"adjust.json",
                                 "--out", self.path/"forbidden")[0], 2)

    def test_bottom_pin_position(self):
        pin = self.parent.pads["R2","1"]
        self.assertAlmostEqual(pin[0][0], 7.247, places=3)
        self.assertEqual(pin[1], "B")

    def test_no_rebuild(self):
        self.spec["rebuild"] = False
        self.assertRaises(ValueError, blueprint.compile_revision, self.spec, self.parent)

    def test_aperture_delta(self):
        result = build_eda.review_windows(self.path.parent, REAL/"Rev"/"native", self.spec)
        self.assertEqual(result["maskT"]["xor_mm2"], 0)
        self.assertAlmostEqual(result["pasteT"]["before_mm2"]-result["pasteT"]["after_mm2"], 1.44, places=5)

