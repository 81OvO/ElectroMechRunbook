"""Offline UI structure, validation and compatible command paths."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from html.parser import HTMLParser
from hashlib import sha256
import base64
import json
import re
import emr
import interactive as ui


EX = Path(__file__).resolve().parents[1]/"examples"
A = EX/"blueprints"/"results"/"A"
C = A/"circuit.json"
P = EX/"active"/"pricing.json"


def command(*argv):
    stream = StringIO()
    with redirect_stdout(stream):
        code = emr.main(list(map(str,argv)))
    return code, json.loads(stream.getvalue())


class Tags(HTMLParser):
    def __init__(self, data):
        super().__init__()
        self.tags = []
        self.feed(data)
        self.close()

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag,dict(attrs)))


class Dashboard(TestCase):
    def setUp(self):
        d = TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.path = Path(d.name)/"review.html"
        self.data = self.path.with_suffix(".json")
        self.price = json.loads(P.read_bytes())

    def send(self,*args):
        return command("report","--interactive",*args,"--output",self.path)

    def generate(self,*args):
        code, d = self.send("--circuit",C,*args)
        self.assertEqual(code,0,d)
        self.assertTrue(d["交互"])
        self.assertFalse(d["release"])
        self.assertEqual(d["html_sha256"],sha256(self.path.read_bytes()).hexdigest())
        return self.path.read_text(encoding="utf8")

    def test_static_default(self):
        self.assertEqual(command("report","--circuit",C,"--output",self.path)[0],0)
        self.assertNotIn("<script",self.path.read_text(encoding="utf8"))

    def test_static_rejects_layers(self):
        self.assertEqual(command("report","--before",A,"--circuit",C,"--output",self.path)[0],2)

    def test_missing_report(self):
        self.assertEqual(self.send("--pricing",P)[0],2)

    def test_duplicate_report(self):
        self.assertEqual(self.send("--circuit",C,"--circuit",C)[0],2)

    def test_exclusive(self):
        self.path.write_bytes(b"old")
        self.assertEqual(self.send("--circuit",C)[0],2)
        self.assertEqual(self.path.read_bytes(),b"old")

    def test_bad_extension(self):
        self.path = self.path.with_suffix(".txt")
        self.assertEqual(self.send("--circuit",C)[0],2)

    def test_duplicates_json(self):
        self.data.write_bytes(b'{"status":1,"status":1}')
        self.assertEqual(self.send("--circuit",self.data)[0],2)

    def test_release_fail_closed(self):
        d = json.loads(C.read_bytes())
        d["release"] = True
        self.data.write_text(json.dumps(d))
        self.assertEqual(self.send("--circuit",self.data)[0],2)

    def test_bad_rollup(self):
        d = json.loads(C.read_bytes())
        d["summary"]["error"] = 1
        self.data.write_text(json.dumps(d))
        self.assertEqual(self.send("--circuit",self.data)[0],2)

    def test_script_integrity(self):
        page = self.generate()
        self.assertEqual(page.count("<script>"),1)
        for tag in ("style","script"):
            code = page.split("<"+tag+">")[1].split("</"+tag+">")[0]
            digest = base64.b64encode(sha256(code.encode()).digest()).decode()
            self.assertIn(tag+"-src 'sha256-"+digest+"'",page)

    def test_csp(self):
        page = self.generate()
        self.assertIn("default-src 'none'",page)
        self.assertIn("connect-src 'none'",page)
        self.assertNotIn("unsafe-",page)

    def test_no_external(self):
        page = self.generate("--pricing",P)
        for tag,attrs in Tags(page).tags:
            self.assertFalse(set(attrs)&{"src","srcset","href","action","style"})
            self.assertFalse(any(k.startswith("on") for k in attrs))
        self.assertNotRegex(page,r"fetch\(|XMLHttpRequest|WebSocket|sendBeacon|innerHTML|https?://")

    def test_badges(self):
        page = self.generate()
        self.assertTrue(all(v in page for v in ui.BADGE.values()))
        self.assertIn("未核完也计入阻断",page)

    def test_filters(self):
        self.assertEqual({a["data-filter"] for t,a in Tags(self.generate()).tags if "data-filter" in a},
                         {"pass","warn","error"})

    def test_missing_prices(self):
        page = self.generate()
        self.assertIn("未试算",page)
        self.assertNotIn('id="pricing"',page)

    def test_price_controls(self):
        page = self.generate("--pricing",P)
        self.assertIn("参考估算，非下单/制造放行",page)
        self.assertEqual({a["id"] for _,a in Tags(page).tags if a.get("type")=="range"},{"count","yield"})

    def test_reject_negative(self):
        self.price["boardFee"] = -1
        with self.assertRaises(ValueError):
            ui._prices(self.price)

    def test_no_boolean(self):
        self.price["items"][0][0] = True
        with self.assertRaises(ValueError):
            ui._prices(self.price)

    def test_zero_pack(self):
        self.price["items"][0][3] = 0
        with self.assertRaises(ValueError):
            ui._prices(self.price)

    def test_invalid_moq(self):
        self.price["items"][0][2] = .5
        with self.assertRaises(ValueError):
            ui._prices(self.price)

    def test_safe_quantity(self):
        self.price["count"] = 501
        with self.assertRaises(ValueError):
            ui._prices(self.price)

    def test_unknown_fields(self):
        self.price["html"] = "</script>"
        with self.assertRaises(ValueError):
            ui._prices(self.price)

    def test_no_empty_cart(self):
        self.price["items"] = []
        with self.assertRaises(ValueError):
            ui._prices(self.price)

    def test_missing_plan_prices(self):
        self.assertIsNone(ui._plan_prices({"用料":[]}))

    def test_svg_inline(self):
        self.data.write_text('<svg viewBox="0 0 10 10"><path d="M0 0L9 9"/></svg>')
        self.assertIn("M0 0L9 9",self.generate("--svg",self.data))

    def test_reject_script_svg(self):
        self.data.write_text('<svg viewBox="0 0 1 1"><script/></svg>')
        self.assertEqual(self.send("--circuit",C,"--svg",self.data)[0],2)

    def test_reject_remote_svg(self):
        self.data.write_text('<svg viewBox="0 0 1 1"><use href="//invalid.example/a"/></svg>')
        self.assertEqual(self.send("--circuit",C,"--svg",self.data)[0],2)

    def test_marker_without_board(self):
        self.data.write_text('[{"label":"A","xy":[0,0]}]')
        self.assertEqual(self.send("--circuit",C,"--markers",self.data)[0],2)

    def test_summary_inspect(self):
        self.assertIn("同版制造复核",self.generate("--inspect",A/"inspect.json"))

    def test_summary_guard(self):
        self.assertIn("改版保护",self.generate("--guard",A/"guard.json"))

    def test_summary_compare(self):
        self.assertIn("跨版差分",self.generate("--compare",A/"compare.json"))

    def test_bad_summary(self):
        d = json.loads((A/"inspect.json").read_bytes())
        d["summary"]["pads"] = -1
        self.data.write_text(json.dumps(d))
        self.assertEqual(self.send("--inspect",self.data)[0],2)

    def test_unknown_is_blocking(self):
        d = json.loads((A/"inspect.json").read_bytes())
        d.update(status="unknown",complete=False,issues=[{"status":"unknown","code":"NO_CAM"}])
        d["检查结果"] = "未核完"
        self.data.write_text(json.dumps(d))
        self.assertEqual(self.send("--inspect",self.data)[0],1)
        self.assertIn("硬阻断事故 · 1",self.path.read_text(encoding="utf8"))

