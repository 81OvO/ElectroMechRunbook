"""Reconcile immutable native exports without opening the editor."""
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import Mock

from build_eda import FILES, strict
from placement_review import review

ROOT = Path(__file__).resolve().parents[1]/"examples/blueprints/results"


def read(p):
    return json.loads(p.read_bytes())


class NativeReview(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.export = self.root/"native"
        self.export.mkdir()
        for name in ("JLCEDA.net", "bom.csv", "pnp.csv", "mil.csv"):
            shutil.copyfile(ROOT/"Rev/native"/name, self.export/name)
        self.shot = read(ROOT/"Rev/reopen.json")
        self.save()

    def save(self):
        (self.root/"reopen.json").write_text(json.dumps(self.shot), encoding="utf8")

    def mutate(self, name, change, rehash=True):
        p = self.export/name
        rows = p.read_text("utf-16").splitlines()
        original = list(rows)
        change(rows)
        self.assertNotEqual(original, rows)
        p.write_bytes(("\n".join(rows)+"\n").encode("utf16"))
        if rehash:
            self.shot["sha256"][name] = hashlib.sha256(p.read_bytes()).hexdigest()
            self.save()
        with self.assertRaises(ValueError):
            review(self.root)

    def test_four_editor_snapshots(self):
        for tag in ("A", "B", "Rev", "beam"):
            root = ROOT/tag
            for stage in ("save", "reopen"):
                snapshot = read(root/(stage+".json"))
                self.assertTrue(strict(snapshot))
                self.assertEqual(set(snapshot["sha256"]), FILES)
            for name in FILES:
                self.assertEqual(hashlib.sha256((root/"native"/name).read_bytes()).hexdigest(),
                                 snapshot["sha256"][name])
            for stage in ("saved", "native"):
                for item in read(root/"result.json")["format"][stage].values():
                    self.assertEqual((item["error"], item["warning"]), (0, 0))
            page, = (root/"native/project").rglob("*.esch2")
            self.assertNotIn(b"data:image/svg", page.read_bytes().lower())
            self.assertEqual(read(root/"mech.json")["status"], "warn")

    def test_exclusion_preserves_original(self):
        result = review(self.root)
        self.assertEqual(result, read(ROOT/"Rev/placement.json"))
        self.assertFalse(result["release"])
        self.assertEqual(result["excluded"], ["C1"])
        self.assertEqual(set(result["fitted"]), {"R1", "R2", "R3", "R4"})
        self.assertEqual(result["fitted"]["R4"]["y"], "11mm")
        self.assertIn("C1", (self.export/"pnp.csv").read_text("utf16"))

    def test_distinct_device_and_manufacturer_part(self):
        self.assertIn("U1", review(ROOT/"beam")["fitted"])

    def test_duplicate(self):
        self.mutate("mil.csv", lambda r: r.append(r[-1]))

    def test_missing_dnp(self):
        self.mutate("pnp.csv", lambda r: r.pop(1))

    def test_bom_gap(self):
        self.mutate("bom.csv", lambda r: r.pop())

    def test_stale_hash(self):
        self.mutate("mil.csv", lambda r: r.reverse(), False)

    def test_centre(self):
        self.mutate("pnp.csv", lambda r: r.__setitem__(-1, r[-1].replace("11mm", "12mm")))

    def test_layer(self):
        self.mutate("mil.csv", lambda r: r.__setitem__(-1, r[-1].replace('"T"', '"B"')))

    def test_flag(self):
        self.shot["sch"][0]["bom"] = False
        self.save()
        with self.assertRaises(ValueError):
            review(self.root)

    def test_uid_collision(self):
        for doc in ("pcb", "sch"):
            for row in self.shot[doc]:
                if row["ref"] == "R2":
                    row["uid"] = "emr1"
        self.save()
        with self.assertRaisesRegex(ValueError, "重复"):
            review(self.root)

    def test_old_format_blocks_native_edit(self):
        from native_format import validate
        bridge = Mock()
        bridge.call.return_value = {"summary": {"error": 1}, "problems": [
            {"severity": "error", "code": "SCHEMA_REQUIRED"}]}
        with self.assertRaisesRegex(ValueError, "原生格式待核"):
            validate(ROOT/"A/native/project", bridge)


    def test_corner_limit(self):
        from blueprint import compile_board
        spec = read(ROOT.parent/"tap.json")
        for value in (True, "5.5", .7, 10, -1):
            with self.subTest(value=value), self.assertRaises(ValueError):
                spec["pours"][0]["cornerCut"] = value
                compile_board(spec)

    def test_corner_via_collision(self):
        from blueprint import compile_board
        spec = read(ROOT.parent/"tap.json")
        spec["pours"][0]["cornerCut"] = 6
        with self.assertRaisesRegex(ValueError, "过孔"):
            compile_board(spec)

    def test_legacy_rectangle(self):
        from blueprint import compile_board
        spec = read(ROOT.parent/"duo.json")
        for pour in spec["pours"]:
            del pour["cornerCut"]
        for pour in compile_board(spec)["pours"]:
            self.assertNotIn("cornerCut", pour)
