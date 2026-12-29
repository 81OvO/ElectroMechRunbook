"""In-memory checks of the plan, readback and native board geometry."""
import json
from pathlib import Path
import unittest

from emrgeo.board import adapt, defaults

try:
    from shapely import union_all
except ImportError:
    union_all = None


EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def fixture(case):
    root = EXAMPLES / case
    native = root / "native"
    spec = json.loads((root / "inspect.json").read_bytes())
    plan = json.loads((native / "plan.json").read_bytes())
    rb = json.loads((native / "readback.json").read_bytes())
    pcb, = (native / "project/pcb").glob("*.epcb2")
    return dict(plan=plan, readback=rb, spec=spec, profile=spec["profile"], pcb_bytes=pcb.read_bytes())


def change(pcb, kind, key, value):
    lines = pcb.decode("utf-8-sig").splitlines()
    for i, line in enumerate(lines):
        header, data = line.split("||", 1)
        if json.loads(header)["type"] == kind and data != "|":
            record = json.loads(data.removesuffix("|"))
            record[key] = value
            lines[i] = header + "||" + json.dumps(record) + "|"
            return "\n".join(lines).encode()
    raise AssertionError("Missing fixture record " + kind)


class Planar(unittest.TestCase):
    def test_motion_contacts_and_no_print(self):
        for case, shift, count, expected_dnp in (
                ("A", 0, 10, []), ("M", 2.54, 10, []), ("B", 2.54, 6, ["R1", "R2"])):
            with self.subTest(case=case):
                data = fixture(case)
                board = adapt(**data)
                self.assertTrue(board["geometry_check"]["native_verified"])
                self.assertEqual(board["units"], "mm")
                self.assertEqual(board["layers"], 2)
                self.assertIsNone(board["layer_z_mm"])
                for k in ("pairs", "vias", "zones", "fills"):
                    self.assertEqual(board[k], [])
                parts = {c["ref"]: c for c in board["components"]}
                pads = {pad["uid"]: pad for c in parts.values() for pad in c["pads"]}
                self.assertEqual(parts["J1"]["assembly"], "non_bom_feature")
                self.assertAlmostEqual(pads["J1.1"]["x"], 3.92 + shift)
                self.assertEqual(parts["R1"]["angle"], 180)
                self.assertGreater(pads["R1.1"]["x"], pads["R1.2"]["x"])
                self.assertEqual((pads["C1.1"]["w"], pads["C1.1"]["h"]), (.76, .85))
                self.assertEqual(sorted(r for r,c in parts.items() if c["assembly"] == "dnp"), expected_dnp)
                self.assertEqual(sum(p["paste"] for p in pads.values()), count)
                self.assertEqual(len(board["silk"]), 8)
                self.assertEqual(len(pads), 14)
                json.dumps(board, allow_nan=False)

    def test_deletion_records_are_not_extra_tracks(self):
        for case, expected in (("A", 0), ("M", 17), ("B", 17)):
            with self.subTest(case=case):
                data = fixture(case)
                lines = [line for line in data["pcb_bytes"].splitlines()
                         if json.loads(line.split(b"||", 1)[0])["type"] == "LINE"]
                self.assertEqual(sum(line.endswith(b"|||") for line in lines), expected)
                self.assertEqual(len(lines), 37 + expected)
                self.assertEqual(len(adapt(**data)["tracks"]), 37)

    def test_explicit_contact_policy_and_preview_label(self):
        data = fixture("A")
        plan, rb = data["plan"], data["readback"]
        spec, profile = defaults(plan, rb, non_bom_features=["J1"])
        preview = adapt(plan, rb, spec, profile)
        self.assertFalse(preview["geometry_check"]["native_verified"])
        data["profile"]["assembly"]["non_bom_features"].append("U1")
        with self.assertRaisesRegex(ValueError, "non_bom_features"):
            adapt(**data)

    def test_native_input_never_falls_back_to_display_values(self):
        edits = (("PAD", "centerX", .25), ("PAD_NET", "padNet", "WRONG"),
                 ("COMPONENT", "x", 1.0), ("LINE", "width", .02),
                 ("STRING", "text", "changed"), ("PRIMITIVE", "path", [[0, 0], [1, 1]]))
        for kind, key, value in edits:
            with self.subTest(record=kind, field=key):
                data = fixture("M")
                data["pcb_bytes"] = change(data["pcb_bytes"], kind, key, value)
                with self.assertRaises(ValueError):
                    adapt(**data)

    def test_mix_plan_or_hide_moved_land(self):
        data = fixture("M")
        data["plan"] = fixture("A")["plan"]
        with self.assertRaises(ValueError):
            adapt(**data)
        data = fixture("B")
        data["readback"]["detail"][0]["center"][0] += .1
        with self.assertRaisesRegex(ValueError, "display"):
            adapt(**data)

    def test_broken_intent_and_unsupported_shapes(self):
        for target, value in (("vias", [dict(at=[100, 200])]), ("outline", []), ("tracks", [])):
            with self.subTest(field=target):
                data = fixture("A")
                data["plan"][target] = value
                with self.assertRaises(ValueError):
                    adapt(**data)


@unittest.skipIf(union_all is None, "Requires the optional geometry dependencies")
class Multilayer(unittest.TestCase):
    def test_stack_planes_and_terminations(self):
        data = fixture("M4")
        b = adapt(**data)
        self.assertEqual((b["layers"], len(b["tracks"]), len(b["vias"])), (4, 175, 77))
        self.assertTrue(all(v["lo"] == 1 and v["hi"] == 4 and v["d"] > v["drill"] > 0 for v in b["vias"]))
        self.assertEqual({f["layer"] for f in b["fills"]}, {2, 3})
        self.assertEqual(len(b["fills"]), 110)
        self.assertEqual(b["layer_z_mm"][0], 0)
        self.assertEqual(len(set(b["layer_z_mm"])), 4)
        self.assertEqual(b["intent_units"], "um")
        self.assertEqual(b["pairs"], data["plan"]["pairs"])
        self.assertEqual(len(b["pairs"]), 1)
        self.assertEqual(sum(len(c["pads"]) for c in b["components"]), 247)
        self.assertEqual(sum(c["assembly"] == "non_bom_feature" for c in b["components"]), 7)
        json.dumps(b, allow_nan=False)

    def test_wrong_layer_or_hole_diameter(self):
        for kind, key, value in (("FILL", "layerId", 1), ("VIA", "holeDiameter", 1.0)):
            with self.subTest(record=kind):
                data = fixture("M4")
                data["pcb_bytes"] = change(data["pcb_bytes"], kind, key, value)
                with self.assertRaises(ValueError):
                    adapt(**data)

    def test_polarity_plane_and_signal_overrides(self):
        data = fixture("M4")
        data["plan"]["pairs"][0]["src"].reverse()
        with self.assertRaisesRegex(ValueError, "polarity"):
            adapt(**data)
        data = fixture("M4")
        data["readback"]["copper"].pop()
        with self.assertRaisesRegex(ValueError, "plane coverage"):
            adapt(**data)
        data = fixture("M4")
        data["profile"]["signals"]["ground_layers"] = [1, 4]
        with self.assertRaisesRegex(ValueError, "reference plane"):
            adapt(**data)


if __name__ == "__main__":
    unittest.main()

