"""Offline tests requiring the geometry wheels."""
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase,skipUnless
from contextlib import redirect_stdout
from io import StringIO
import json
import emr
from interactive_view import overlay

EX = Path(__file__).resolve().parents[1]/"examples"
A = EX/"blueprints"/"results"/"A"
R = A.parent/"Rev"
GEO = find_spec("shapely") and find_spec("numpy")


@skipUnless(GEO,"geometry")
class ActiveGeometry(TestCase):
    def side(self,w=0,h=0,layer=1):
        from emrgeo.discovery import pad_side
        return pad_side(dict(layerId=layer,hole=dict(width=w,height=h,holeType="ROUND")),"T")

    def test_surface(self):
        self.assertEqual(self.side(),"T")

    def test_through(self):
        self.assertEqual(self.side(1,1,12),"*")

    def test_false_zero(self):
        with self.assertRaises(ValueError):
            self.side(False,0)

    def test_wrong_layer(self):
        with self.assertRaises(ValueError):
            self.side(layer=12)

    def test_wrong_kind(self):
        from emrgeo.discovery import pad_side
        with self.assertRaises(ValueError):
            pad_side({"hole":"round"},"B")

    def test_document_only(self):
        from emrgeo.discovery import Evidence
        b=Evidence()
        b.read("Document.GDL","G04 Layer: DocumentLayer*\n%FSLAX45Y45*%")
        self.assertFalse(b.issues)

    def test_unknown_document(self):
        from emrgeo.discovery import Evidence
        b=Evidence()
        b.read("Document.GDL","G04 Layer: Extra*\n%FSLAX45Y45*%")
        self.assertEqual(b.issues[0]["code"],"LAYER_UNKNOWN")

    def test_five_layers(self):
        html=overlay({"before":A/"native","after":R/"native"},[],[])
        self.assertEqual(html.count("data-mode="),3)
        self.assertEqual(html.count("data-switch="),5)
        self.assertEqual(html.count("viewBox="),1)
        for key in ("metal","paste","silk","mask","holes"):
            self.assertEqual(html.count(f'data-layer="{key}"'),2)

    def test_marker_escape(self):
        html=overlay({"after":A/"native"},[],[{"xy":[7,8],"label":"<script>"}])
        self.assertIn("&lt;script&gt;",html)
        self.assertNotIn("<script>",html)

    def test_marker_outside(self):
        with self.assertRaises(ValueError):
            overlay({"after":A/"native"},[],[{"xy":[-80,8],"label":"X"}])

    def test_defect_pin(self):
        html=overlay({"before":A/"native","after":R/"native"},
                     [{"issues":[{"ref":"C1","pin":"1","code":"PASTE_EXTRA","revision":"parent"}]}],[])
        self.assertEqual(html.count("data-point="),1)
        self.assertIn("16.30, 14.00",html)

    def test_compare_legacy(self):
        with TemporaryDirectory() as d:
            dest=Path(d)/"test.json"
            with redirect_stdout(StringIO()) as stream:
                code=emr.main(["compare",str(EX/"A"/"inspect.json"),str(EX/"B"/"inspect.json")])
            self.assertEqual(code,0)
            dest.write_text(stream.getvalue(),encoding="utf8")
            with redirect_stdout(StringIO()) as stream:
                code=emr.main(["report","--compare",str(dest),"--interactive","--output",str(dest.with_suffix(".html"))])
            self.assertEqual(code,0)
            self.assertEqual(json.loads(stream.getvalue())["检查结果"],"通过")

