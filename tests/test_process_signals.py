"""Synthetic paths and post-drill images in mm. No native project required."""
from copy import deepcopy
from importlib.util import find_spec
import json
import unittest

if any(find_spec(name) is None for name in ("shapely", "numpy")):
    raise unittest.SkipTest("差分与参考地测试需要 Shapely 和 NumPy")

from shapely import Point, box

from emrgeo.signals.engine import run


def ring(x, y, radius):
    return list(Point(x, y).buffer(radius, quad_segs=32).exterior.coords)


def hole(ctx, net, x, y):
    vias = ctx["board"]["vias"]
    ctx["cam"]["drills"].append(dict(net=net, expected=f"v{len(vias)}", a=[x, y], b=[x, y],
                                     lo=1, hi=4, plated=True, d=.16, layers=[1, 2, 3, 4]))
    vias.append(dict(net=net, x=x, y=y, lo=1, hi=4, d=.32, drill=.16))
    for f in ctx["cam"]["fills"]:
        if f["net"] == net or f["net"] == "REF":
            f["holes"].append(ring(x, y, .08 if f["net"] == net else .2))


def example(change_layer=False):
    """Five-mm pair on two unequal splits with the second arm entered backwards."""
    pair = dict(p="A", n="B", src=["J.1", "J.2"], dst=["K.1", "K.2"],
                spacing=500, skew=100, max_uncoupled=300)
    board = dict(layers=4, units="mm", layer_z_mm=[0., .2, 1.2, 1.4], pairs=[pair], intent_units="um",
                 tracks=[], vias=[], components=[])
    bottom = 4 if change_layer else 1
    for label, x, layer in [("J", 0, 1), ("K", 5, bottom)]:
        pads = [dict(uid=f"{label}.{i}", net=net, x=x, y=y, layers=[layer])
                for i, (net, y) in enumerate([("A", 0.), ("B", .5)], start=1)]
        board["components"].append(dict(ref=label, pads=pads))
    fills = [dict(net="REF", layer=k, poly=box(-1, -1, 8, 2).exterior.coords[:], holes=[]) for k in (2, 3)]
    for net, y, split in [("A", 0., 2), ("B", .5, 3)]:
        for layer, x1, x2 in [(bottom, 5, split), (1, split, 0)]:
            board["tracks"].append(dict(net=net, layer=layer, w=.1, a=[x1, y], b=[x2, y]))
        for k in sorted({1, bottom}):
            low, high = ((0, 5) if bottom == 1 else ((0, split) if k == 1 else (split, 5)))
            fills.append(dict(net=net, layer=k, poly=box(low-.17, y-.17, high+.17, y+.17).exterior.coords[:],
                              holes=[]))
    ctx = dict(board=board, cam=dict(post_drill=True, units="mm", layers=4, fills=fills, drills=[]),
               profile=dict(signals=dict(ground_net="REF", ground_layers=[2, 3], via_radius_mm=1.5)))
    if change_layer:
        hole(ctx, "A", 2, 0)
        hole(ctx, "B", 3, .5)
        hole(ctx, "REF", 2.5, 1)
    return ctx


class SignalScreen(unittest.TestCase):
    def test_order_units_and_immutable(self):
        ctx = example()
        saved = deepcopy(ctx)
        result = run(ctx)
        self.assertEqual(ctx, saved)
        self.assertEqual(result, run(ctx))
        self.assertEqual(result["status"], "pass")
        pair = result["pairs"][0]
        self.assertEqual(pair["parallel_mm"], 5.)
        self.assertAlmostEqual(pair["min_edge_gap_mm"], .4)
        self.assertAlmostEqual(result["summary"]["min_nominal_edge_gap_mm"], .4)
        self.assertAlmostEqual(result["summary"]["spacing_tolerance_mm"], .025)
        self.assertZeroSkew(result)
        ctx["board"]["intent_units"] = "mm"
        ctx["board"]["pairs"][0].update(spacing=.5, skew=.1, max_uncoupled=.3)
        self.assertEqual(run(ctx), result)
        json.dumps(result, allow_nan=False)

    def assertZeroSkew(self, result):
        self.assertEqual(result["summary"]["max_skew_xy_mm"], 0.)
        self.assertEqual(result["summary"]["max_skew_3d_mm"], 0.)

    def test_no_pairs_requires_explicit_declaration(self):
        empty = run({"board": {"pairs": []}})
        self.assertFalse(empty["summary"]["applicable"])
        self.assertEqual(empty["applicability"], "not_applicable")
        self.assertEqual(run({"board": {}})["status"], "unknown")

    def test_spacing_and_skew(self):
        ctx = example()
        ctx["board"]["pairs"][0]["spacing"] = 550
        self.assertEqual(run(ctx)["findings"][0]["code"], "PAIR_INTENT_LIMIT")
        ctx["profile"]["signals"]["spacing_tolerance_mm"] = .05
        self.assertEqual(run(ctx)["status"], "pass")
        ctx["board"]["tracks"][2]["a"][0] = 4.8
        ctx["board"]["components"][1]["pads"][1]["x"] = 4.8
        result = run(ctx)
        self.assertEqual(result["status"], "warn")
        self.assertAlmostEqual(result["summary"]["max_skew_xy_mm"], .2)
        self.assertAlmostEqual(result["summary"]["intent_max_uncoupled_mm"], .2)

    def test_cut_reference_crosses_track_join(self):
        ctx = example()
        ctx["cam"]["fills"][0]["holes"].append(box(1.6, -.1, 2.1, .1).exterior.coords[:])
        result = run(ctx)
        self.assertEqual(result["status"], "warn")
        self.assertEqual(result["findings"][0]["code"], "GROUND_PROJECTION_GAP")
        self.assertAlmostEqual(result["summary"]["axis_off_gnd_mm"], .5)
        self.assertAlmostEqual(result["summary"]["longest_gap_mm"], .5)

    def test_no_substitution_of_adjacent_or_same_net(self):
        ctx = example()
        ctx["cam"]["fills"][0]["net"] = "UNRELATED"
        self.assertEqual(run(ctx)["summary"]["axis_off_gnd_mm"], 10.)
        ctx["cam"]["fills"][2]["net"] = "UNRELATED"
        result = run(ctx)
        self.assertEqual(result["status"], "fail")
        self.assertIn("SIGNAL_AXIS_UNSUPPORTED", {f["code"] for f in result["findings"]})
        self.assertEqual(result["summary"]["intent_pairs_ok"], 0)

    def test_layer_change_and_ground_via(self):
        ctx = example(True)
        result = run(ctx)
        self.assertZeroSkew(result)
        self.assertEqual(result["summary"]["transitions"], 2)
        self.assertEqual(result["pairs"][0]["positive"]["length_3d_mm"], 6.4)
        self.assertAlmostEqual(result["summary"]["axis_off_gnd_mm"], .8)
        self.assertAlmostEqual(result["summary"]["min_parallel_mm"], 4.)
        self.assertEqual(result["summary"]["ground_beyond_all"], 0)
        self.assertEqual(result["summary"]["signal_legs_on_copper"], 2)
        ctx["profile"]["signals"]["via_radius_mm"] = .8
        result = run(ctx)
        self.assertEqual(result["summary"]["ground_beyond_all"], 1)
        self.assertIn("GROUND_VIA_DISTANCE", {f["code"] for f in result["findings"]})

    def test_isolated_ground_annulus(self):
        ctx = example(True)
        ctx["cam"]["fills"][1]["holes"][-1] = ring(2.5, 1, .25)
        ctx["cam"]["fills"].append(dict(net="REF", layer=3, poly=ring(2.5, 1, .16),
                                         holes=[ring(2.5, 1, .08)]))
        result = run(ctx)
        self.assertEqual(result["summary"]["ground_candidates_all"], 0)
        self.assertEqual(result["summary"]["ground_beyond_all"], 2)
        self.assertIsNone(result["summary"]["ground_worst_mm"])

    def test_filled_in_ground_drill_is_not_stitch_evidence(self):
        ctx = example(True)
        ctx["cam"]["fills"][1]["holes"].pop()
        self.assertEqual(run(ctx)["summary"]["ground_candidates_all"], 0)

    def test_stack_and_input_guards(self):
        ctx = example()
        del ctx["board"]["layer_z_mm"]
        self.assertIsNone(run(ctx)["summary"]["max_skew_3d_mm"])
        for change in (lambda c: c["cam"].update(post_drill=False),
                       lambda c: c["cam"].update(mode="cache"),
                       lambda c: c["cam"].update(plates_inferred_from_board=True),
                       lambda c: c["cam"]["fills"][0].update(layer=5),
                       lambda c: c.update(archive_sha256="different"),
                       lambda c: c["cam"]["drills"][0].update(plated=False),
                       lambda c: c["board"]["pairs"][0].update(src=["J.2", "J.1"]),
                       lambda c: c["board"].update(intent_units="mil"),
                       lambda c: c["board"]["tracks"][0].update(mid=[3., .2]),
                       lambda c: c["board"]["tracks"].pop(),
                       lambda c: c["profile"]["signals"].update(pairs=[]),
                       lambda c: c["profile"]["signals"].update(spacing_tolerance_mm=float("nan"))):
            ctx = example(True)
            change(ctx)
            with self.assertRaises(ValueError):
                run(ctx)
