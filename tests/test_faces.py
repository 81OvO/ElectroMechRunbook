"""Offline controls on two-layer and four-layer fixtures."""
from importlib.util import find_spec
from pathlib import Path
from unittest import TestCase, skipUnless
import xml.etree.ElementTree as ET
from interactive_view import overlay, _path

EX = Path(__file__).resolve().parents[1] / "examples"


@skipUnless(find_spec("shapely") and find_spec("numpy"),"geometry")
class TwoFaces(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = overlay({"after": EX/"blueprints/results/A/native"},[],[])
        cls.svg = ET.fromstring("<svg" + cls.html.split("<svg")[1].split("</svg>")[0] + "</svg>")

    def test_drill_shared(self):
        self.assertEqual(len(self.svg.findall('.//*[@data-layer="holes"]')),1)
        self.assertFalse(self.svg.findall('.//*[@data-face]//*[@data-layer="holes"]'))

    def test_orientation(self):
        self.assertIn("底面未镜像",self.html)

    def test_controls(self):
        self.assertEqual(self.html.count("data-bottom="),4)
        self.assertEqual(self.html.count("data-side="),2)

    def test_visible_top(self):
        self.assertEqual(self.svg.find('.//*[@data-face="T"]').get("class"),"")
        self.assertEqual(self.svg.find('.//*[@data-face="B"]').get("class"),"off")

    def test_bottom_labels(self):
        self.assertEqual([n.get("data-bottom-ref") for n in self.svg.findall('.//*[@data-bottom-ref]')],["R2"])

    def test_windows(self):
        self.assertEqual(len(self.svg.findall('.//*[@data-window]')),2)
        self.assertEqual(len(self.svg.findall('.//*[@data-layer="pasteB"]')),2)

    def test_bottom_layers(self):
        bottom = self.svg.find('.//*[@data-face="B"]')
        self.assertEqual({e.get("data-layer") for e in bottom.findall(".//*[@data-layer]")},
                         {"metalB","maskB","pasteB","silkB"})

    def test_four_layer(self):
        from emrgeo.discovery import discover
        root = EX/"AD/native"
        data = overlay({"before":root},[],[])
        self.assertIn("底面锡膏缺层", data)
        self.assertIn(_path(discover(root).plots["L4"].image),data)
