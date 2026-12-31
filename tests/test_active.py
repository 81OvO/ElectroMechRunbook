"""Multi-terminal constraints, offline only."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
import json

import blueprint
from build_eda import check_terminals

BASE = Path(__file__).resolve().parents[1] / "examples" / "active"


class Active(TestCase):
    def setUp(self):
        self.b = json.loads((BASE/"beam.json").read_bytes())
        parts = {p["ref"]:p for p in self.b["parts"]}
        self.u, self.led, self.input = parts["U1"], parts["LED1"], parts["J1"]
        self.pads = [{"ref":"U1", "pins":[[k,v] for k,v in self.u["nets"].items()]}]
        self.pins = {k:dict(number=k, **v) for k,v in self.u["terminals"].items()}
        self.net = {"components":{"test":{"props":{"Designator":"U1"}, "pinInfoMap":self.pins}}}

    def invalid(self):
        with self.assertRaises(ValueError):
            blueprint.compile_board(self.b)

    def review(self):
        with TemporaryDirectory() as d:
            return blueprint.preflight(blueprint.compile_board(self.b),Path(d))

    def check(self):
        check_terminals([self.u],self.net,self.pads)

    def test_library_symbols(self):
        self.assertEqual(self.u["terminals"]["3"], {"name":"Vin","net":"5V"})
        self.assertEqual(self.led["terminals"]["2"]["name"],"K")

    def test_preflight(self):
        d = self.review()
        self.assertEqual(d["status"],"pass")
        self.assertEqual(d["summary"]["components"],11)

    def test_flip_led(self):
        self.led["nets"] = {"1":"GND","2":"LAMP"}
        self.invalid()

    def test_reverse_rails(self):
        self.u["nets"]["2"], self.u["nets"]["3"] = "5V","3V3"
        self.invalid()

    def test_header(self):
        self.input["terminals"]["2"]["net"] = "5V"
        self.invalid()

    def test_omitted_tab(self):
        self.u["nets"]["4"] = self.u["nets"]["2"]
        self.invalid()

    def test_four_terminal_tab(self):
        self.u["nets"]["4"] = self.u["nets"]["2"]
        self.u["terminals"]["4"] = self.u["terminals"]["2"].copy()
        self.assertEqual(blueprint.compile_board(self.b)["parts"][4]["nets"]["4"],"3V3")

    def test_extra_pin(self):
        self.led["terminals"]["3"] = {"name":"A","net":"5V"}
        self.invalid()

    def test_unexpected_key(self):
        self.u["terminals"]["2"]["pin"] = "1"
        self.invalid()

    def test_empty_name(self):
        self.u["terminals"]["1"]["name"] = ""
        self.invalid()

    def test_bad_type(self):
        self.u["terminals"] = []
        self.invalid()

    def test_missing_name(self):
        del self.led["terminals"]["1"]["name"]
        self.invalid()

    def test_export_match(self):
        self.check()

    def test_symbol_mismatch(self):
        self.pins["2"]["name"] = "Vin"
        with self.assertRaises(ValueError):
            self.check()

    def test_exported_pin_alias(self):
        self.pins["extra"] = self.pins["1"].copy()
        with self.assertRaises(ValueError):
            self.check()

    def test_missing_physical_pin(self):
        self.pads[0]["pins"].pop()
        with self.assertRaises(ValueError):
            self.check()

    def test_wrong_physical_net(self):
        self.pads[0]["pins"][0][1] = "5V"
        with self.assertRaises(ValueError):
            self.check()

    def test_missing_input_cap(self):
        self.b["parts"] = [p for p in self.b["parts"] if p["ref"] != "C1"]
        self.assertIn("DECOUPLING_MISSING",[i["code"] for i in self.review()["issues"]])

    def test_limit_missing(self):
        self.b["parts"] = [p for p in self.b["parts"] if p["ref"] != "R1"]
        self.assertIn("LED_LIMIT_MISSING",[i["code"] for i in self.review()["issues"]])

    def test_fuse_missing(self):
        self.b["parts"] = [p for p in self.b["parts"] if p["ref"] != "F1"]
        self.assertIn("FUSE_MISSING",[i["code"] for i in self.review()["issues"]])

    def test_input_clamp_missing(self):
        self.b["parts"] = [p for p in self.b["parts"] if p["ref"] != "ESD1"]
        self.assertIn("ESD_MISSING",[i["code"] for i in self.review()["issues"]])

