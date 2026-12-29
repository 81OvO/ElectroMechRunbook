"""Self-contained, dimensioned Gerber and drill counterexamples in memory."""
from hashlib import sha256
from importlib.util import find_spec
from io import BytesIO
import json
from pathlib import Path
import unittest
from unittest.mock import patch
from zipfile import ZipFile

if any(find_spec(name) is None for name in ("shapely", "numpy")):
    raise unittest.SkipTest("实铜测试需要 Shapely 和 NumPy")

from emrgeo.metal.engine import run


def plot(side, operations=""):
    return f"""G04 Layer: {side}*
%FSLAX45Y45*%
%MOMM*%
%ADD10R,0.2X0.2*%
%ADD11C,0.1*%
%ADD12C,0.4*%
{operations}
M02*
"""


def bore(label, location, plated=True):
    return f""";Layer: {label}
;TYPE={'PLATED' if plated else 'NON_PLATED'}
M48
METRIC,LZ,0000.00000
T01C0.20000
%
G05
G90
T01
{location}
M30
"""


def package(files):
    data = BytesIO()
    with ZipFile(data, "w") as archive:
        for name, body in files.items():
            archive.writestr(name, body)
    return data.getvalue()


def region(y0, y1):
    """Narrow rectangle centered on x=1, dimensions given in plot ticks."""
    return f"""G36*
G01X95000Y{y0}D02*
G01X105000Y{y0}D01*
G01X105000Y{y1}D01*
G01X95000Y{y1}D01*
G01X95000Y{y0}D01*
G37*
"""


def pad(pin, net, x, y, layer=1):
    poly = [[x+i*.1, y+j*.1] for i, j in ((-1,-1), (1,-1), (1,1), (-1,1))]
    return dict(pin=pin, uid=f"J.{pin}", net=net, layers=[layer], x=x, y=y, drill=0,
                w=.2, h=.2, shape="rect", poly=poly)


def trace(net, y, start=0, end=2, layer=1):
    return dict(net=net, layer=layer, a=[start, y], b=[end, y], w=.1)


def parallel():
    """Two rows of rectangular lands separated by 0.80 mm edge to edge."""
    parts = [dict(ref="J", pads=[pad(1, "P", 0, 0), pad(2, "P", 2, 0),
                                 pad(3, "Q", 0, 1), pad(4, "Q", 2, 1)])]
    board = dict(units="mm", layers=2, nets=["P", "Q"], rules={"clearance": .2},
                 components=parts, tracks=[trace("P", 0), trace("Q", 1)], vias=[])
    top = """D10*
X0Y0D03*
X200000Y0D03*
X0Y100000D03*
X200000Y100000D03*
D11*
X0Y0D02*
X200000Y0D01*
X0Y100000D02*
X200000Y100000D01*"""
    return board, {"top.GTL": plot("TOP", top), "bottom.GBL": plot("BOTTOM")}


def through():
    board = dict(units="mm", layers=2, nets=["N"], rules={"clearance": .2},
                 components=[dict(ref="J", pads=[pad(1, "N", 0, 0), pad(2, "N", 2, 0, 2)])],
                 tracks=[trace("N", 0, end=1), trace("N", 0, start=1, layer=2)],
                 vias=[dict(x=1, y=0, net="N", d=.4, drill=.2, lo=1, hi=2)])
    files = {}
    for name, side, x in (("top.GTL", "TOP", 0), ("bottom.GBL", "BOTTOM", 200000)):
        files[name] = plot(side, f"""D10*
X{x}Y0D03*
G04 Via Start*
D12*
X100000Y0D03*
G04 Via End*
D11*
X{x}Y0D02*
X100000Y0D01*""")
    for name in ("PTH_Through", "PTH_Through_Via"):
        files[f"Drill_{name}.DRL"] = bore(name, "X1.00000Y0.00000")
    return board, files


class MetalTests(unittest.TestCase):
    def evaluate(self, board, files, digest=None):
        raw = package(files)
        ctx = dict(archive=Path("gerber.zip"), board=board, cam={"old": True},
                   archive_sha256=digest or sha256(raw).hexdigest())
        with patch.object(Path, "read_bytes", return_value=raw) as read:
            try:
                result = run(ctx)
            except ValueError:
                self.assertNotIn("cam", ctx)
                raise
            read.assert_called_once()
        cam = ctx["cam"]
        self.assertNotIn("old", cam)
        self.assertEqual(cam["mode"], "raw")
        self.assertTrue(cam["post_drill"])
        self.assertEqual(cam["archive_sha256"], sha256(raw).hexdigest())
        json.dumps([cam, result], allow_nan=False)
        return result, cam

    def test_empty_bottom_and_no_drill(self):
        result, cam = self.evaluate(*parallel())
        self.assertEqual(result["status"], "pass")
        self.assertEqual(result["layers"]["2"]["islands"], 0)
        self.assertEqual(cam["drills"], [])
        self.assertEqual(len(cam["fills"]), 2)
        self.assertEqual(result["summary"]["connected"], 2)
        self.assertAlmostEqual(result["summary"]["min_clearance_mm"], .8)
        self.assertEqual(set(result["clearance"]["minimum"]["nets"]), {"P", "Q"})

    def test_missing_plot_does_not_inherit_planned_conductivity(self):
        board, files = parallel()
        files["top.GTL"] = files["top.GTL"].replace("X200000Y0D01*", "")
        result, cam = self.evaluate(board, files)
        self.assertEqual(result["status"], "fail")
        self.assertEqual(cam["opens"], ["P"])
        self.assertIn("missing_track", [row["code"] for row in result["findings"]])
        self.assertEqual(result["summary"]["connected"], 1)

    def test_plotted_bridge_detected_without_model_net(self):
        board, files = parallel()
        bridge = "X100000Y0D02*\nX100000Y100000D01*\n"
        files["top.GTL"] = files["top.GTL"].replace("M02*", bridge + "M02*")
        result, cam = self.evaluate(board, files)
        self.assertEqual(result["status"], "fail")
        self.assertEqual(cam["physical_shorts"][0]["nets"], ["P", "Q"])
        self.assertEqual(result["summary"]["shorts"], 1)
        self.assertEqual(result["summary"]["opens"], 0)
        self.assertEqual(cam["fills"], [])
        self.assertIsNone(result["summary"]["min_clearance_mm"])

    def test_unplanned_region_does_not_disappear(self):
        for low, high, shorts, unnamed in ((200000, 210000, 0, 1),
                                          (0, 50000, 0, 0), (0, 100000, 1, 1)):
            with self.subTest(region=(low, high)):
                board, files = parallel()
                files["top.GTL"] = files["top.GTL"].replace("M02*", region(low, high)+"M02*")
                result, cam = self.evaluate(board, files)
                self.assertEqual(result["status"], "fail")
                self.assertIn("extra_region", [row["code"] for row in result["findings"]])
                self.assertEqual(len(cam["physical_shorts"]), shorts)
                self.assertEqual(len(cam["unassigned_fills"]), unnamed)

    def test_region_header_may_precede_via_section(self):
        board, files = parallel()
        tile = dict(net="P", layer=1, poly=[[.95,0], [1.05,0], [1.05,.5], [.95,.5]], holes=[])
        board.update(zones=[tile], fills=[dict(tile, zone_index=0)])
        operations = "G04 PolygonModel Start*\n" + region(0, 50000) + "G04 Via Start*\nG04 Via End*\n"
        files["top.GTL"] = files["top.GTL"].replace("M02*", operations + "M02*")
        result, _ = self.evaluate(board, files)
        self.assertEqual(result["status"], "pass")
        self.assertEqual(result["artwork"]["region_screen"]["located_fills"], 1)

    def test_region_union_catches_balanced_missing_and_duplicate_strips(self):
        for offset in (0, -5000):
            with self.subTest(middle_strip_shift=offset):
                board, files = parallel()
                tile = dict(net="P", layer=1, poly=[[.95,0], [1.05,0], [1.05,.5], [.95,.5]], holes=[])
                board.update(zones=[tile], fills=[dict(tile, zone_index=0)])
                strips = region(0, 20000) + region(20000+offset, 30000+offset) + region(30000, 50000)
                files["top.GTL"] = files["top.GTL"].replace("M02*", strips + "M02*")
                result, _ = self.evaluate(board, files)
                self.assertEqual(result["status"], "fail" if offset else "pass")
                if offset:
                    finding, = [f for f in result["findings"] if f["code"] == "region_delta"]
                    self.assertAlmostEqual(finding["delta_mm2"], 0)
                    self.assertAlmostEqual(finding["extent_error_mm"], 0)
                    self.assertAlmostEqual(finding["xor_mm2"], .005)

    def test_no_hidden_commands_in_comments_or_unclosed_sections(self):
        bridge = "G54D11*G01X100000Y0D02*G01X100000Y100000D01*\n"
        for malformed in ("G04 note*" + bridge, "G04 note*" + region(0, 100000),
                          "G04 Track Start*\n", "G04 PolygonModel Start*\nG04 Track Start*\n"):
            with self.subTest(operation=malformed):
                board, files = parallel()
                files["top.GTL"] = files["top.GTL"].replace("M02*", malformed + "M02*")
                with self.assertRaises(ValueError):
                    self.evaluate(board, files)

    def test_reject_unmapped_holes_and_unknown_drill_formats(self):
        for net in ("", "OTHER"):
            board, files = through()
            board["vias"][0]["net"] = net
            with self.assertRaises(ValueError):
                self.evaluate(board, files)
        for suffix in ("XLN", "TXT"):
            board, files = parallel()
            files["Drill_NPTH_Through."+suffix] = bore("NPTH_Through", "X1.0Y0.0", False)
            with self.assertRaises(ValueError):
                self.evaluate(board, files)
        board, files = parallel()
        del board["units"]
        with self.assertRaises(ValueError):
            self.evaluate(board, files)

    def test_same_layer_axis_diagnostics(self):
        for ticks, status, kind in ((0, "fail", "exact"), (1, "warn", "near"),
                                    (2, "warn", "near"), (3, "pass", None)):
            with self.subTest(offset_ticks=ticks):
                board, files = parallel()
                board["tracks"].append(trace("P", ticks/100000, 1.7, .3))
                duplicate = f"X170000Y{ticks}D02*\nX30000Y{ticks}D01*\n"
                files["top.GTL"] = files["top.GTL"].replace("M02*", duplicate + "M02*")
                result, _ = self.evaluate(board, files)
                self.assertEqual(result["status"], status)
                self.assertEqual(result["summary"]["overlaps"], int(kind is not None))
                if kind:
                    for source in ("plan", "cam"):
                        row, = result["axes"][source]
                        self.assertEqual(row["kind"], kind)
                        self.assertAlmostEqual(row["common_mm"], 1.4)
                        self.assertAlmostEqual(row["max_offset_mm"], ticks/100000)

    def test_spacing_and_missing_rule(self):
        for gap, status, count in ((.798, "warn", "clearance_narrow"),
                                   (.801, "warn", "clearance_below"), (None, "unknown", None)):
            with self.subTest(nominal=gap):
                board, files = parallel()
                board["rules"] = {"clearance": gap} if gap else {}
                result, _ = self.evaluate(board, files)
                self.assertEqual(result["status"], status)
                self.assertAlmostEqual(result["summary"]["min_clearance_mm"], .8)
                if count:
                    self.assertEqual(result["summary"][count], 1)
                    self.assertAlmostEqual(result["clearance"]["minimum"]["margin_mm"], .8-gap)

    def test_through_hole_is_subtracted_once_per_layer(self):
        result, cam = self.evaluate(*through())
        self.assertEqual(result["status"], "pass")
        self.assertEqual(result["summary"]["connected"], 1)
        hole, = cam["drills"]
        self.assertEqual(hole["expected"], "v0")
        self.assertEqual(hole["layers"], [1, 2])
        self.assertTrue(result["artwork"]["via_table_checked"])
        self.assertEqual(len(cam["fills"]), 2)
        for copper in cam["fills"]:
            ring, = copper["holes"]
            self.assertAlmostEqual(max(x for x, y in ring) - min(x for x, y in ring), .2)

    def test_missing_annulus_breaks_cross_layer_path(self):
        board, files = through()
        files["bottom.GBL"] = files["bottom.GBL"].replace("%ADD12C,0.4*%", "%ADD12C,0.1*%")
        result, cam = self.evaluate(board, files)
        self.assertEqual(result["status"], "fail")
        self.assertIn("barrel_contact", [row["code"] for row in result["findings"]])
        self.assertEqual(cam["drills"][0]["layers"], [1])
        self.assertEqual(cam["opens"], ["N"])

    def test_unplated_slot_severs_line(self):
        board, files = parallel()
        slot = dict(uid="H.1", pin=1, layers=[], x=1, y=0, net="", drill=.2,
                    drill_w=.2, drill_h=.8)
        board["components"].append(dict(ref="H", pads=[slot]))
        files["Drill_NPTH_Through.DRL"] = bore("NPTH_Through", "X1.0Y-0.3G85X1.0Y0.3", False)
        result, cam = self.evaluate(board, files)
        self.assertEqual(result["status"], "fail")
        self.assertIn("npth_intersects_copper", [row["code"] for row in result["findings"]])
        self.assertEqual(cam["opens"], ["P"])
        self.assertFalse(cam["drills"][0]["plated"])
        self.assertEqual(result["summary"]["image_errors"], 0)

    def test_mismatched_or_missing_drill(self):
        for bad in ("missing", "via", "plating", "span", "dialect"):
            with self.subTest(reason=bad):
                board, files = through()
                if bad == "missing":
                    del files["Drill_PTH_Through.DRL"]
                elif bad == "via":
                    files["Drill_PTH_Through_Via.DRL"] = bore("PTH_Through_Via", "X2.0Y0.0")
                elif bad == "plating":
                    files["Drill_PTH_Through.DRL"] = bore("PTH_Through", "X1.0Y0.0", False)
                elif bad == "span":
                    board["vias"][0]["hi"] = 1
                else:
                    files["Drill_PTH_Through.DRL"] = bore("PTH_Through", "G02X1.0Y0.0")
                with self.assertRaises(ValueError):
                    self.evaluate(board, files)

    def test_reject_layer_and_format_errors(self):
        for bad in ("missing", "side", "duplicate", "operation", "units", "digest"):
            with self.subTest(reason=bad):
                board, files = parallel()
                digest = None
                if bad == "missing":
                    del files["bottom.GBL"]
                elif bad == "side":
                    files["bottom.GBL"] = plot("TOP")
                elif bad == "duplicate":
                    files["other.GBL"] = plot("BOTTOM")
                elif bad == "operation":
                    files["bottom.GBL"] = plot("BOTTOM", "G02X10Y20D01*")
                elif bad == "units":
                    files["top.GTL"] = files["top.GTL"].replace("MOMM", "MOIN")
                else:
                    digest = "0"*64
                with self.assertRaises(ValueError):
                    self.evaluate(board, files, digest)
