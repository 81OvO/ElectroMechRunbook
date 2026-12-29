"""Small original, in-memory manufacturing plots. No editor, disk writes or network."""
from copy import deepcopy
from hashlib import sha256
from importlib.util import find_spec
from io import BytesIO
import json
import unittest
from zipfile import ZipFile

if find_spec("numpy") and find_spec("shapely"):
    from emrgeo.assembly.engine import run
else:
    raise unittest.SkipTest("工艺几何测试需要 NumPy 和 Shapely")


# A single 1 mm square land, centred at (1, 1) mm.
FLASH = "G54D10*\nG01X100000Y100000D03*"
STROKE = "G54D10*\nG01X0Y100000D02*\nG01X200000Y100000D01*"


def plot(label, body, tool="R,1X1"):
    return (f"G04 Layer: {label}*\n%FSLAX45Y45*%\n%MOMM*%\n"
            f"%ADD10{tool}*%\nG75*\n{body}\nM02*\n")


def rect(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def fixture(state="populated", face="T", paste=FLASH, mask=FLASH, ink="", other_ink="",
            mask_tool="R,1X1", paste_tool="R,1X1", alter=None):
    """Synthesize a new Gerber ZIP plus the corresponding board/CAM inputs."""
    layer = 1 if face == "T" else 4
    pad = dict(pin="7", uid="X8.7", net="S", layers=[layer], x=1.0, y=1.0,
               poly=rect(.5, .5, 1.5, 1.5), pad_type="smd", paste=state == "populated",
               mask_expansion_mm=0, paste_expansion_mm=0)
    part = dict(ref="X8", fit=state == "populated", pads=[pad], assembly=state)
    board = dict(units="mm", layers=4, components=[part], vias=[], outline=rect(-1, -1, 3, 3))
    plots = {}
    for side, prefix in (("T", "TOP"), ("B", "BOT")):
        plots[f"layer.G{side}S"] = plot(prefix + "_SOLDER_MASK", mask if face == side else "", mask_tool)
        plots[f"layer.G{side}O"] = plot(prefix + "_SILK", ink if face == side else other_ink, "C,0.1")
        if side == face and paste is not None:
            plots[f"layer.G{side}P"] = plot(prefix + "_PASTE_MASK", paste, paste_tool)
    if alter is not None:
        alter(plots)
    archive = BytesIO()
    with ZipFile(archive, "w") as z:
        for name, body in plots.items():
            z.writestr(name, body)
    digest = sha256(archive.getvalue()).hexdigest()
    copper = dict(layer=layer, net="S", poly=deepcopy(pad["poly"]), holes=[])
    cam = dict(post_drill=True, units="mm", layers=4, archive_sha256=digest, drills=[], fills=[copper])
    return dict(board=board, cam=cam, archive=archive, archive_sha256=digest)


def drill(ctx, x, lo=1, hi=4):
    ctx["board"]["vias"].append(dict(net="S", d=.4, drill=.2, x=x, y=1, lo=lo, hi=hi))
    ctx["cam"]["drills"].append(dict(expected="v0", net="S", plated=True, d=.2,
                                     a=[x, 1], b=[x, 1], lo=lo, hi=hi))


class AssemblyTests(unittest.TestCase):
    def test_fresh_raw_plots_and_immutable_context(self):
        ctx = fixture()
        before = deepcopy((ctx["board"], ctx["cam"]))
        result = run(ctx)
        self.assertEqual("pass", result["status"])
        self.assertFalse(result["release"])
        self.assertEqual(1, result["summary"]["mask_contours_checked"])
        self.assertEqual(1, result["summary"]["paste_contours_checked"])
        self.assertEqual(0, result["summary"]["silk_mask_windows"])
        self.assertEqual(0, result["summary"]["silk_paste_windows"])
        self.assertEqual(before, (ctx["board"], ctx["cam"]))
        self.assertEqual(result, run(ctx))
        json.dumps(result, allow_nan=False)

    def test_dnp_residue_on_either_face(self):
        for face in ("T", "B"):
            with self.subTest(face=face):
                clean = run(fixture("dnp", face=face, paste=None))
                self.assertEqual("pass", clean["status"])
                self.assertEqual(1, clean["summary"]["dnp_refs"])
                self.assertEqual(0, clean["summary"]["dnp_paste_windows"])
                result = run(fixture("dnp", face=face))
                self.assertEqual("fail", result["status"])
                self.assertIn("DNP_PASTE", {r["code"] for r in result["findings"]})
                self.assertEqual(1, result["summary"]["dnp_paste_windows"])
                self.assertEqual(1, result["summary"]["dnp_paste_refs"])
                hit, = result["inventory"]["dnp_paste"]
                self.assertEqual(("X8.7", face, 1), (hit["pad"], hit["side"], hit["over_land_mm2"]))

    def test_dnp_under_shifted_paste_and_exact_tangent(self):
        for x, n in ((199999, 1), (200000, 0)):
            result = run(fixture("dnp", paste=FLASH.replace("X100000", f"X{x}")))
            self.assertEqual("fail", result["status"])  # extra print, even at tangency
            self.assertEqual(n, result["summary"]["dnp_paste_windows"])

    def test_bare_contact_is_not_dnp_or_unspecified(self):
        clean = run(fixture("non_bom_feature", paste=None))
        self.assertEqual("pass", clean["status"])
        self.assertEqual(0, clean["summary"]["dnp_refs"])
        for state in ("non_bom_feature", None):
            result = run(fixture(state))
            self.assertEqual("fail", result["status"])
            self.assertIn("EXCLUDED_PASTE", {r["code"] for r in result["findings"]})
            self.assertEqual(0, result["summary"]["dnp_refs"])
        unclear = run(fixture(None, paste=None))
        self.assertEqual("unknown", unclear["status"])
        self.assertEqual(1, unclear["summary"]["unspecified_refs"])
        bad = fixture("dnp", paste=None)
        bad["profile"] = {"assembly": {"non_bom_features": ["X8"]}}
        with self.assertRaises(ValueError):
            run(bad)

    def test_repeated_silk_union_and_face_separation(self):
        for face, label in (("T", "top"), ("B", "bottom")):
            clean = run(fixture(face=face, other_ink=STROKE))
            self.assertEqual("pass", clean["status"])
            result = run(fixture(face=face, ink=STROKE + "\n" + STROKE))
            self.assertEqual("fail", result["status"])
            self.assertEqual({"silk_mask", "silk_paste"}, {r["code"] for r in result["findings"]})
            for kind in ("mask", "paste"):
                key = "silk_" + kind
                self.assertEqual(1, result["summary"][key + "_windows"])
                self.assertAlmostEqual(.1, result["summary"][key + "_" + label + "_mm2"])
                hit = next(r for r in result["findings"] if r["code"] == key)
                self.assertEqual(["X8.7"], hit["pads"])
                self.assertEqual(2, len(hit["operations"]))

    def test_silk_mask_only_on_clean_no_print_land(self):
        result = run(fixture("dnp", ink=STROKE, paste=None))
        self.assertEqual("fail", result["status"])
        self.assertEqual({"silk_mask"}, {r["code"] for r in result["findings"]})
        self.assertEqual(1, result["summary"]["silk_mask_windows"])
        self.assertEqual(0, result["summary"]["silk_paste_windows"])

    def test_blank_face_with_and_without_declared_text(self):
        for face, layer in (("T", 3), ("B", 4)):
            ctx = fixture(face=face, other_ink=STROKE)
            ctx["board"]["silk"] = [dict(layer=layer, text="hidden", visible=False),
                                    dict(layer=layer, text=" ", visible=True)]
            self.assertEqual("pass", run(ctx)["status"])
            ctx["board"]["silk"] += [dict(layer=layer, text="X8", visible=True),
                                     dict(layer=layer, text="1")]
            result = run(ctx)
            self.assertEqual("fail", result["status"])
            hit, = result["findings"]
            self.assertEqual(("SILK_EMPTY", face, 2), (hit["code"], hit["side"], hit["declared"]))

    def test_concentric_shape_or_size_change(self):
        for kind in ("paste", "mask"):
            for tool in ("R,1.2X1", "R,0.9X1", "C,1"):
                with self.subTest(kind=kind, tool=tool):
                    result = run(fixture(**{kind + "_tool": tool}))
                    self.assertEqual("fail", result["status"])
                    self.assertEqual(1, result["summary"]["contour_mismatches"])
                    entry, = result["inventory"]["mismatches"]
                    self.assertEqual((kind, "contour"), (entry["kind"], entry["reason"]))

    def test_duplicate_or_missing_openings(self):
        for layer in ("mask", "paste"):
            for body in (FLASH + "\n" + FLASH, ""):
                result = run(fixture(**{layer: body}))
                self.assertEqual("fail", result["status"])
                self.assertEqual(1, result["summary"]["intent_mismatches"])

    def test_via_bore_contact_and_gap(self):
        for x, touching, incursion, tangent, near in (
            (1.59999, 1, 1, 0, 0), (1.6, 1, 0, 1, 0),
            (1.61, 0, 0, 0, 1), (1.61001, 0, 0, 0, 0),
        ):
            with self.subTest(x=x):
                ctx = fixture()
                drill(ctx, x)
                result = run(ctx)
                self.assertEqual("warn", result["status"])  # annulus still under the opening
                s = result["summary"]
                self.assertEqual(touching, s["via_smd_pairs"])
                self.assertEqual(incursion, s["mask_via_drill_pairs"])
                self.assertEqual(tangent, s["mask_via_drill_tangent_pairs"])
                self.assertEqual(near, s["mask_near_via_drill_pairs"])
                self.assertAlmostEqual(x - 1.6, s["mask_min_via_drill_mm"])
                self.assertEqual(1, s["mask_via_land_pairs"])
                json.dumps(result, allow_nan=False)
        ctx = fixture(face="B")
        drill(ctx, 1.0, hi=2)
        self.assertEqual("pass", run(ctx)["status"])

    def test_foreign_copper_measured_by_layer_and_net(self):
        for x, incursions, tangencies, near in ((1.49999, 1, 0, 0), (1.5, 0, 1, 0), (1.51, 0, 0, 1)):
            ctx = fixture()
            ctx["cam"]["fills"].extend([
                dict(layer=1, net="Y", poly=rect(x, 0, 2, 2)),
                dict(layer=4, net="Z", poly=rect(0, 0, 2, 2)),
            ])
            result = run(ctx)
            self.assertEqual("warn", result["status"])
            s = result["summary"]
            self.assertEqual(incursions, s["mask_foreign_pairs"])
            self.assertEqual(tangencies, s["mask_foreign_tangent_pairs"])
            self.assertEqual(near, s["mask_near_foreign_pairs"])

    def test_missing_mixed_or_unassigned_copper(self):
        for removed in ("post_drill", "archive_sha256", "units", "layers"):
            with self.subTest(removed=removed):
                ctx = fixture()
                del ctx["cam"][removed]
                with self.assertRaises(ValueError):
                    run(ctx)
        ctx = fixture()
        ctx["cam"]["archive_sha256"] = "0" * 64
        with self.assertRaises(ValueError):
            run(ctx)
        for fills in ([], [dict(layer=4, net="S", poly=rect(0, 0, 2, 2))],
                      [dict(layer=1, net="S", poly=rect(2, 2, 3, 3))]):
            ctx = fixture()
            ctx["cam"]["fills"] = fills
            result = run(ctx)
            self.assertEqual("unknown", result["status"])
            self.assertEqual(1, result["summary"]["unbound_smd_faces"])
            self.assertIn("SMD_COPPER_UNKNOWN", {r["code"] for r in result["findings"]})
        ctx = fixture("dnp")
        ctx["cam"]["fills"] = []
        self.assertEqual("fail", run(ctx)["status"])

    def test_raw_measurement_rejects_cached_or_nominal_geometry(self):
        ctx = fixture()
        ctx["cam"].update(mode="raw", plates_inferred_from_board=False, additional_model_copper=False)
        self.assertEqual("pass", run(ctx)["status"])
        for key, value in (("mode", "cached"), ("mode", None), ("additional_model_copper", True),
                           ("plates_inferred_from_board", True)):
            with self.subTest(key=key, value=value):
                broken = deepcopy(ctx)
                broken["cam"][key] = value
                with self.assertRaises(ValueError):
                    run(broken)

    def test_missing_duplicate_or_unsupported_plot(self):
        for change in (
            lambda plots: plots.pop("layer.GTP"),
            lambda plots: plots.pop("layer.GBS"),
            lambda plots: plots.update({"copy.GTO": plots["layer.GTO"]}),
            lambda plots: plots.update({"layer.GTP": plot("BOT_PASTE_MASK", FLASH)}),
            lambda plots: plots.update({"layer.GTP": plot("TOP_PASTE_MASK", "%LPC*%")}),
            lambda plots: plots.update({"layer.GTO": plot("TOP_SILK", "G04 Note*G01X0Y0D02*")}),
        ):
            with self.assertRaises(ValueError):
                run(fixture(alter=change))
