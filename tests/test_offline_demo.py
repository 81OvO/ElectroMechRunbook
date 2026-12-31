"""Demo increments only. Geometry is optional for Basic."""
from contextlib import redirect_stdout
from importlib.util import find_spec
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import emr
import offline_demo


def invoke(*args):
    buf = StringIO()
    with redirect_stdout(buf):
        code = emr.main(["demo", *map(str, args)])
    return code, json.loads(buf.getvalue())


class Basic(unittest.TestCase):
    def test_case_invalid(self):
        self.assertEqual(invoke("--case", "missing")[0], 2)

    def test_dependency_missing(self):
        with patch.dict("sys.modules", {"numpy": None}):
            code, result = invoke()
        self.assertEqual(code, 2)
        self.assertIn("requirements-geometry.txt", result["原因"])

    def test_wrong_probe(self):
        issue = dict(code="MOUNT", ref="H2", severity="error")
        self.assertFalse(offline_demo._probe_ok(dict(status="error", issues=[issue]), [("MOUNT", "H1")]))

    def test_supply_stock(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            stock, plan, code = offline_demo._supply(root, False)
            self.assertEqual((code, stock["buy_qty"], stock["available"]), (0, 18, 60))
            self.assertEqual(stock["quote_source"], "readonly_tiers")
            self.assertEqual(plan["单套净用"], "0.25")
            self.assertEqual(plan["首批参考小计"], "4.50")
            self.assertFalse(plan["放行"])
            self.assertEqual(json.loads((root / "synthetic.json").read_bytes())[0]["source_status"], "snapshot")

    def test_supply_short(self):
        with TemporaryDirectory() as folder:
            stock, plan, code = offline_demo._supply(Path(folder), True)
            self.assertEqual((code, stock["shortfall"]), (1, 1))
            self.assertIsNone(plan["首批参考小计"])


@unittest.skipUnless(find_spec("numpy") and find_spec("shapely"), "geometry")
class Geometry(unittest.TestCase):
    def setUp(self):
        self.out = Path(self.enterContext(TemporaryDirectory())) / "样板 1"

    def test_beam_and_links(self):
        with patch("socket.socket.connect", side_effect=AssertionError("network")):
            code, data = invoke("--out", self.out)
        self.assertEqual(code, 0, data)
        self.assertEqual(data["boards"], dict(beam=dict(inspect="pass", circuit="pass", mech="warn")))
        self.assertFalse(data["release"])
        self.assertEqual(data["unexpected"], [])
        self.assertEqual(data["mech"]["hole"], ["H1/MOUNT"])
        self.assertEqual(set(data["mech"]["port"]), {"J1/PLUG", "J1/OPENING"})
        self.assertEqual(set(data["mech"]["lid"]), {"C1/HEIGHT", "L1/HEIGHT"})
        self.assertEqual(data, json.loads((self.out / "summary.json").read_bytes()))
        page = Path(data["index"]).read_text(encoding="utf8")
        self.assertIn("铜边待核", page)
        self.assertIn("1.25 mm", page)
        for stem in ["beam", "layout", "port", "lid", "hole"]:
            self.assertIn(f'href="{stem}.html"', page)
            html = (self.out / (stem + ".html")).read_text(encoding="utf8")
            self.assertIn('href="index.html"', html)
            self.assertIn("connect-src 'none'", html)
            if stem == "beam":
                self.assertIn('data-side="B"', html)
                self.assertIn("NATIVE", html)

    def test_all_faults(self):
        code, data = invoke("--case", "all", "--with-faults", "--out", self.out)
        self.assertEqual(code, 1, data)
        self.assertEqual(data["unexpected"], [])
        self.assertEqual(set(data["boards"]), {"beam", "A", "B", "Rev"})
        page = Path(data["index"]).read_text(encoding="utf8")
        self.assertEqual(page.count("机电和柱禁布区铺铜须另查"), 3)
        self.assertIn("机电和柱禁布区铺铜须另查", (self.out / "Rev.html").read_text(encoding="utf8"))
        self.assertEqual(data["faults"][0]["code"], "UNDERVOLTAGE")
        self.assertEqual(data["faults"][0]["ref"], "C17")
        self.assertEqual(data["synthetic"]["shortfall"], 1)
        self.assertIsNone(data["首批参考小计"])

    def test_wrong_model_fails(self):
        import mech
        original = mech.run

        def swap(board, case):
            return original(board.with_name("hole.json") if board.name == "port.json" else board, case)

        with patch.object(mech, "run", swap):
            code, data = invoke("--out", self.out)
        self.assertEqual(code, 1)
        self.assertEqual(data["unexpected"], ["port"])

    def test_preserve_existing(self):
        self.out.mkdir()
        page = self.out / "index.html"
        page.write_bytes(b"keep")
        self.assertEqual(invoke("--out", self.out)[0], 2)
        self.assertEqual(page.read_bytes(), b"keep")
