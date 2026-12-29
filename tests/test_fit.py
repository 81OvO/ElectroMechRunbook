"""Offline checks of the optional fit command. No board editor required."""

from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from fit import run


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "examples" / "fit"


def request(name):
    return json.loads((DATA / (name + ".json")).read_bytes())


def encode(value):
    return json.dumps(value, ensure_ascii=False).encode("utf-8")


class FitTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "fit" / "case.json"
        self.path.parent.mkdir()
        shutil.copytree(DATA / "reference", self.path.parent / "reference")

    def check(self, data):
        self.path.write_bytes(encode(data))
        return run(self.path)

    def test_cli_standard_library_only(self):
        for name, code in (("moved", 0), ("old-opening", 1), ("side", 0), ("side-shift", 1),
                           ("lid", 0), ("tall", 1), ("mounts", 0), ("misaligned", 1),
                           ("locked", 1), ("unknown", 1)):
            with self.subTest(name=name):
                result = subprocess.run(
                    [sys.executable, "-B", "-X", "utf8", "-S", str(ROOT / "emr.py"),
                     "fit", str(DATA / (name + ".json"))],
                    cwd=self.path.parent, capture_output=True, timeout=20,
                )
                self.assertEqual(result.returncode, code, (result.stdout, result.stderr))
                self.assertEqual(json.loads(result.stdout)["status"], "pass" if code == 0 else "fail")

    def test_opening_tracks_the_two_real_captures(self):
        moved, = run(DATA / "moved.json")["checks"]
        old, = run(DATA / "old-opening.json")["checks"]
        self.assertEqual([p["anchor"] for p in moved["evidence"]], [[7.73, 3.2], [10.27, 3.2]])
        self.assertEqual(moved["board_shift"], [2.54, 0, 0])
        self.assertEqual(moved["window_shift"], [2.54, 0])
        self.assertEqual((old["offset"], old["gap"], old["shortfall"]), (2.54, -1.94, 2.34))
        self.assertEqual(old["suggest_window"], moved["window"])
        self.assertEqual((moved["before"]["gap"], moved["reuse"]["gap"], moved["gap"]),
                         (0.6, -1.94, 0.6))

    def test_reject_changed_proof_project_or_capture(self):
        data = request("moved")
        for case in ("A", "M"):
            shutil.copytree(DATA.parent / case / "native", self.path.parents[1] / case / "native")
        self.assertEqual(self.check(data)["status"], "pass")
        native = self.path.parents[1] / "M" / "native"
        for name in ("proof.json", "plan.json", "readback.json", "project/project.eprj3"):
            path = native / name
            raw = path.read_bytes()
            path.write_bytes(raw + b" ")
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.check(data)
            path.write_bytes(raw)

        # Updating one digest cannot turn incompatible board evidence into a valid move.
        capture = json.loads((native / "readback.json").read_bytes())
        pad = next(row for row in capture["detail"] if row["ref"] == "J1")
        pad["center"][0] += 1
        raw = encode(capture)
        (native / "readback.json").write_bytes(raw)
        proof = json.loads((native / "proof.json").read_bytes())
        proof["files"]["readback.json"] = sha256(raw).hexdigest()
        (native / "proof.json").write_bytes(encode(proof))
        data["opening"]["native"]["after"]["sha256"] = sha256(encode(proof)).hexdigest()
        with self.assertRaises(ValueError):
            self.check(data)

    def test_side_axes_and_radial_boundary(self):
        data = request("side")
        opening = data["opening"]
        opening["window"] = [13.45, 5.8]
        row, = self.check(data)["checks"]
        self.assertEqual((row["axes"], row["projected"], row["delta"]), ("YZ", [13.6, 6], [0.15, 0.2]))
        self.assertEqual((row["status"], row["offset_margin"], row["margin"]), ("pass", 0, 0))
        opening["window"][0] = 13.449999
        self.assertEqual(self.check(data)["checks"][0]["reasons"], ["offset"])
        opening["window"] = [13.6, 5.799999]
        self.assertEqual(self.check(data)["checks"][0]["reasons"], ["clearance"])
        opening["direction"] = "+Y"
        self.assertEqual(self.check(data)["checks"][0]["reasons"], ["direction_mismatch"])

    def test_top_rotates_with_board(self):
        data = request("side")
        opening = data["opening"]
        opening.update(direction="+Z", normal="+Z", after=[3, 4, 0], size=[5, 10])
        for angle, xy, dims in ((0, [43, 8], [8.2, 3.4]), (90, [36, 7], [3.4, 8.2]),
                                (180, [37, 0], [8.2, 3.4]), (270, [44, 1], [3.4, 8.2])):
            data["frame"]["rotation"] = angle
            opening["window"] = xy
            row, = self.check(data)["checks"]
            self.assertEqual((row["projected"], row["envelope"]), (xy, dims))
            self.assertEqual(row["status"], "pass" if angle % 180 else "fail")

    def test_lid_shortfall_and_tie(self):
        data = request("tall")
        high, other = self.check(data)["checks"]
        self.assertEqual((high["ref"], high["xy"], high["top"]), ("C7", [30, 9], 15.6))
        self.assertEqual((high["gap"], high["shortfall"], other["gap"]), (-0.6, 1.4, 5.25))
        for part in data["lid"]["parts"]:
            part["height"] = 10.7
        result = self.check(data)
        self.assertEqual(result["status"], "pass")
        self.assertEqual(result["summary"]["lid_min"], dict(complete=True, gap=0.8, refs=["C7", "U3"]))

    def test_unknowns_do_not_hide_other_failures(self):
        data = request("unknown")
        data["mounts"] = request("locked")["mounts"]
        del data["opening"]["direction"]
        del data["lid"]["parts"][0]["height"]
        result = self.check(data)
        self.assertEqual(result["status"], "fail")
        self.assertEqual([r["status"] for r in result["checks"][:4]], ["unknown", "unknown", "pass", "fail"])
        self.assertEqual(result["summary"]["lid_min"], dict(complete=False, gap=5.25, refs=["U3"]))
        data["lid"]["parts"][1]["height"] = None
        self.assertEqual(self.check(data)["summary"]["lid_min"], dict(complete=False, gap=None, refs=[]))

    def test_moving_a_locked_post_with_the_hole_still_fails(self):
        rows = run(DATA / "misaligned.json")["checks"]
        self.assertEqual([r["offset"] for r in rows], [0.5, 0, 0.6, 0])
        self.assertEqual(rows[2]["suggest_post_xy"], [20, 7.6])
        first = run(DATA / "locked.json")["checks"][0]
        self.assertEqual((first["offset"], first["lock_delta"], first["reasons"]), (0, [-0.4, 0.3], ["lock"]))
        self.assertEqual((first["suggest_hole_xy"], first["suggest_post_xy"]), ([3, 4], [36, 7]))

    def test_radial_mount_not_axis_limits(self):
        data = request("mounts")
        pair = data["mounts"]["pairs"][0]
        pair["xy"] = [3.12, 4.16]
        self.assertEqual(self.check(data)["status"], "pass")
        pair["xy"] = [3.15, 4.15]
        self.assertEqual(self.check(data)["checks"][0]["reasons"], ["offset"])

    def test_pairs_locks_and_limits_are_bound_to_reference(self):
        for change in ({"post": "P2"}, {"hole": "H5"}, {"locked": False}, {"tolerance": 0.5}):
            data = request("mounts")
            data["mounts"]["pairs"][0].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.check(data)
        data = request("mounts")
        data["mounts"]["pairs"].pop()
        with self.assertRaises(ValueError):
            self.check(data)
        baseline = self.path.parent / "reference" / "mounts.json"
        changed = json.loads(baseline.read_bytes())
        changed["pairs"][0]["locked"] = False
        baseline.write_bytes(encode(changed))
        with self.assertRaises(ValueError):
            self.check(request("locked"))

    def test_malformed_inputs(self):
        for bad in (0, -1, False, "10", 0.0000001, float("nan"), float("inf")):
            data = request("lid")
            data["lid"]["parts"][0]["height"] = bad
            with self.subTest(height=bad), self.assertRaises(ValueError):
                self.check(data)
        for change in (dict(unit="mil"), dict(frame={"rotation": 45, "origin": [0, 0, 0]}),
                       dict(unsupported=True), dict(lid={"parts": [], "z": 10, "clearance": 1})):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.check({**request("lid"), **change})
        data = request("mounts")
        data["mounts"]["reference"]["path"] = "../unexpected.json"
        with self.assertRaises(ValueError):
            self.check(data)
        self.path.write_bytes(b'{"unit":"mm","unit":"mm"}')
        with self.assertRaisesRegex(ValueError, "重复"):
            run(self.path)
