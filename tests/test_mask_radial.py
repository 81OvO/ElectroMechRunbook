"""Read the plot primitives for every case. No fitted circles or CAM rewrites."""
from math import cos, hypot, pi
from pathlib import Path
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from emrgeo.assembly.artwork import _parse
from emrgeo.assembly.radial import measure
from emrgeo.review import inspect
from emrgeo.wp_assembly import _mask_features


def plot(*commands):
    raw = "\n".join(("G04 Layer: TOP_SOLDER_MASK*", "%FSLAX45Y45*%", "%MOMM*%",
                     "G75*", *commands, "M02*"))
    rows, _ = _parse(raw, "TOP_SOLDER_MASK")
    row, = rows
    return row


def flash(d=".68", x=0, y=0):
    return plot(f"%ADD10C,0{d}*%", "D10*", f"X{x}Y{y}D03*")


def arc(r=34000, direction="G03"):
    return plot("G36*", f"X{r}Y0D02*", f"{direction}X{r}Y0I{-r}J0D01*", "G37*")


def hole(x=0, y=0, d=.6):
    return dict(xy=(x, y), a=(x, y), b=(x, y), d=d, plated=False)


def screen(row, drill):
    uid = "J1.NP1"
    board = dict(geometry_check=dict(pad_measurements={uid: dict(native_mm=drill["xy"])}))
    cam = dict(drills=[dict(drill, expected=uid), dict(hole(5, 5), expected="J1.NP2")])
    window = dict(row, side="T", kind="mask", locator=uid)
    findings = []
    masks = _mask_features(board, cam, [window], dict(T=[], B=[]), findings)
    return masks[uid+":T"], [r["code"] for r in findings]


class RadialTests(unittest.TestCase):
    def test_circle_mesh_is_not_the_measured_boundary(self):
        r, codes = screen(flash(), hole())
        self.assertLess(r["mesh_mm"], .04)
        self.assertEqual((r["source"], r["actual_mm"], r["margin_mm"]), ("C_D03", .04, 0.))
        # The real WP contract independently requires the native polygon.
        self.assertEqual(codes, ["WP_MASK_LOCATOR"])

    def test_flash_short_by_one_micrometre(self):
        r, codes = screen(flash(".678"), hole())
        self.assertEqual((r["actual_mm"], r["margin_mm"]), (.039, -.001))
        self.assertIn("WP_MASK_RADIAL", codes)

    def test_shorter_than_nominal_by_less_than_a_plot_tick(self):
        r, codes = screen(flash(".679998"), hole())
        self.assertEqual(r["actual_mm"], .039999)
        self.assertIn("WP_MASK_RADIAL", codes)

    def test_eccentric_flash_uses_exported_hole(self):
        r = measure(flash(x=1011000, y=579000), hole(10.1106, 5.7908))
        self.assertEqual((r["actual_mm"], r["below_limit"]), (.039, True))
        self.assertAlmostEqual(hypot(r["nearest_mm"][0]-10.11, r["nearest_mm"][1]-5.79), .34)

    def test_offset_exact_tangency(self):
        r = measure(flash(".682"), hole(.0006, -.0008))
        self.assertEqual((r["actual_mm"], r["below_limit"]), (.04, False))

    def test_enlarged_cutter(self):
        r, codes = screen(flash(), hole(d=.602))
        self.assertEqual(r["actual_mm"], .039)
        self.assertIn("WP_MASK_RADIAL", codes)

    def test_outside_is_signed(self):
        r = measure(flash(), hole(.8, 0))
        self.assertEqual((r["actual_mm"], r["below_limit"]), (-.76, True))

    def test_full_cw_arc_mesh_does_not_trigger(self):
        r, codes = screen(arc(direction="G02"), hole())
        self.assertEqual((r["source"], r["arc_edges"], r["actual_mm"]), ("G36_ARCS", 1, .04))
        self.assertLess(r["mesh_mm"], .04)
        self.assertNotIn("WP_MASK_RADIAL", codes)

    def test_512_rendered_chords_are_not_512_plotted_lines(self):
        with patch("emrgeo.assembly.artwork.SAG_MM", .34*(1-cos(pi/511.5))):
            for row in (flash(), arc()):
                r, codes = screen(row, hole())
                self.assertEqual((r["vertices"], r["straight_edges"]), (512, 0))
                self.assertAlmostEqual(r["mesh_mm"], .34*cos(pi/512)-.3, places=12)
                self.assertEqual(r["actual_mm"], .04)
                self.assertNotIn("WP_MASK_RADIAL", codes)

    def test_two_ccw_arcs_with_modal_interpolation(self):
        row = plot("G36*", "X34000Y0D02*", "G03X-34000Y0I-34000J0D01*",
                   "X34000Y0I34000J0D01*", "G37*")
        r = measure(row, hole(0, -.001))
        self.assertEqual((r["arc_edges"], r["actual_mm"], r["nearest_mm"]), (2, .039, [0., -.34]))
        self.assertTrue(r["below_limit"])

    def test_short_arc_never_passes(self):
        r, codes = screen(arc(33900), hole())
        self.assertEqual((r["actual_mm"], r["nominal_shortfall_nm"]), (.039, 1000.))
        self.assertIn("WP_MASK_RADIAL", codes)

    def test_major_arc_before_a_chord(self):
        row = plot("G36*", "X34000Y0D02*", "G02X0Y34000I-34000J0D01*",
                   "G01X34000Y0D01*", "G37*")
        r = measure(row, hole())
        self.assertEqual((r["source"], r["nearest_mm"]), ("G36_MIXED", [.17, .17]))
        self.assertAlmostEqual(r["actual_mm"], hypot(.17, .17)-.3)
        self.assertTrue(r["below_limit"])

    def test_minor_arc_excludes_other_quadrants(self):
        # The right-hand cap is outside the drill. The closest point is
        # on its straight chord, never on the unplotted left semicircle.
        row = plot("G36*", "X0Y-34000D02*", "G03X0Y34000I0J34000D01*",
                   "G01X0Y-34000D01*", "G37*")
        r = measure(row, hole(-.32, 0))
        self.assertEqual((r["actual_mm"], r["nearest_mm"]), (-.62, [0., 0.]))

    def test_inconsistent_radii_are_not_promoted_to_a_circle(self):
        row = plot("G36*", "X34000Y0D02*", "G02X0Y34001I-34000J0D01*",
                   "G01X34000Y0D01*", "G37*")
        with self.assertRaisesRegex(ValueError, "首尾半径"):
            measure(row, hole())

    def test_inner_contour_is_measured(self):
        row = plot("G36*", "X50000Y0D02*", "G02X50000Y0I-50000J0D01*",
                   "X40000Y0D02*", "G03X40000Y0I-3050J0D01*", "G37*")
        r = measure(row, hole())
        self.assertEqual((r["actual_mm"], r["nearest_mm"]), (.039, [.339, 0.]))
        self.assertTrue(r["below_limit"])

    def test_no_fitting_circle_to_equal_radius_vertices(self):
        row = plot("G36*", "X34000Y0D02*", "X0Y34000D01*", "X-34000Y0D01*",
                   "X0Y-34000D01*", "X34000Y0D01*", "G37*")
        r = measure(row, hole())
        self.assertEqual((r["source"], r["straight_edges"]), ("G36_G01", 4))
        self.assertAlmostEqual(r["actual_mm"], hypot(.17, .17)-.3)
        self.assertTrue(r["below_limit"])

    def test_linear_exact_limit(self):
        row = plot("G36*", "X34000Y34000D02*", "X-34000Y34000D01*", "X-34000Y-34000D01*",
                   "X34000Y-34000D01*", "X34000Y34000D01*", "G37*")
        r = measure(row, hole())
        self.assertEqual((r["actual_mm"], r["below_limit"]), (.04, False))

    def test_slot_is_not_a_round_drill(self):
        with self.assertRaises(ValueError):
            measure(flash(), dict(hole(), b=(.001, 0)))

    def test_real_gerber_has_no_arc_in_either_mask(self):
        root = Path(__file__).resolve().parents[1]/"examples/WP"
        result = inspect(root/"inspect.json", full=True)
        self.assertFalse(any(r["code"] == "WP_MASK_LOCATOR" for r in result["issues"]))
        with ZipFile(root/"native/gerber.zip") as z:
            for side in ("Top", "Bottom"):
                data = z.read(f"Gerber_{side}SolderMaskLayer.G{side[0]}S").decode("utf-8-sig")
                findings = [r for r in result["issues"] if r["code"] == "WP_MASK_RADIAL"
                            and r["face"] == side[0]]
                self.assertEqual(len(findings), 2)
                for r in findings:
                    self.assertEqual((r["straight_edges"], r["arc_edges"]), (512, 0))
                    self.assertAlmostEqual(r["actual_mm"], .039987946478, places=12)
                    self.assertAlmostEqual(r["nominal_shortfall_nm"], 12.053521942, places=8)
                    self.assertAlmostEqual(r["ideal_512_sag_nm"], 6.400403916, places=8)
                    self.assertTrue(data.splitlines()[r["nearest_line"]-1].startswith("G01X"))

    def test_c3_process_gap_remains_visible(self):
        root = Path(__file__).resolve().parents[1]/"examples/WD"
        result = inspect(root/"inspect.json", full=True)
        via = result["stages"]["assembly"]["geometry"]["mask"]["nearest"]["via_land"]
        self.assertEqual(via["pads"], ["C3.2"])
        self.assertAlmostEqual(via["gap_mm"], .085, places=5)
        j1, = [r for r in result["issues"] if r["code"] == "WP_J1_PROCESS"]
        self.assertAlmostEqual(j1["plotted_min_mm"], .15)
        self.assertAlmostEqual(j1["npth_min_mm"], .200099990002)

