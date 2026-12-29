"""只在临时副本中注入失误。所有断言均通过公开的 guard.run 入口。"""

from hashlib import sha256
import json
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory
import unittest

import guard


SAMPLES = Path(__file__).resolve().parents[1] / "examples" / "guard"


def index(folder):
    return {f.relative_to(folder).as_posix(): sha256(f.read_bytes()).hexdigest()
            for f in folder.rglob("*") if f.is_file()}


def codes(report):
    return {x["code"] for x in report["findings"]}


class GuardExamples(unittest.TestCase):
    def test_approved_move(self):
        result = guard.run(SAMPLES / "move.json")
        self.assertEqual("pass", result["status"], result["findings"])
        d = result["details"]
        self.assertEqual([7.73, 3.2], d["moved"]["J1"]["before_mm"])
        self.assertEqual([10.27, 3.2], d["moved"]["J1"]["actual_mm"])
        self.assertEqual(["U1"], d["locked_refs"])
        self.assertEqual(["GND", "SCL", "SDA", "V33"], d["affected_nets"])
        self.assertEqual((20, 17, 17), tuple(len(d[k]) for k in ("retained", "removed", "added")))
        self.assertEqual(set(d["manual_lines"]), set(d["retained"]))
        self.assertEqual(2, len(d["manual_text"]))
        self.assertEqual(10, result["summary"]["schematic_text_count"])
        self.assertEqual([9, 11], d["locked_components"]["U1"]["actual_mm"])
        self.assertTrue(all(row["retained"] for row in d["protected_pcb_text"]))
        self.assertTrue(all(d["integrity"].values()))
        json.dumps(result, allow_nan=False)

    def test_conflict_rejected_with_intact_snapshot(self):
        result = guard.run(SAMPLES / "conflict.json")
        self.assertEqual({"EDGE_CONFLICT"}, codes(result))
        hit = result["findings"][0]
        self.assertEqual(("J1.4", "right", 18.0), (hit["pad"], hit["side"], hit["edge_mm"]))
        self.assertAlmostEqual(18 - (7.73 + 7.62 + 3.81 + .8), hit["gap_mm"])
        self.assertEqual(2.46, hit["shortfall_mm"])
        self.assertEqual([-2.46, 0], hit["correction_mm"])
        info = result["rollback"]
        self.assertTrue(info["verified"])
        self.assertFalse(info["wrote_files"])
        self.assertEqual(info["baseline_sha256"], info["snapshot_sha256"])

    def test_latest_original_is_never_replaced(self):
        result = guard.run(SAMPLES / "drift.json")
        self.assertEqual({"ORIGINAL_DRIFT"}, codes(result))
        self.assertFalse(result["summary"]["original_matches"])
        self.assertTrue(result["rollback"]["verified"])
        self.assertIn("禁止覆盖", result["rollback"]["action"])


class GuardCopies(unittest.TestCase):
    def setUp(self):
        home = TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.root = Path(home.name)
        self.path = self.root / "move.json"
        self.cfg = json.loads((SAMPLES / "move.json").read_bytes())
        for name in ("baseline", "current", "candidate", "rollback"):
            copytree(SAMPLES / self.cfg[name], self.root / name)
            self.cfg[name] = name
        self.r = self.cfg["request"]
        self.candidate = self.root / "candidate"

    def check(self, *expected):
        self.path.write_text(json.dumps(self.cfg), encoding="utf-8")
        before = index(self.root)
        result = guard.run(self.path)
        self.assertEqual(before, index(self.root), "只读检查改写了输入")
        self.assertEqual("fail", result["status"], result)
        self.assertTrue(set(expected) <= codes(result), result["findings"])
        return result

    def edit(self, kind, match, **delta):
        """独立改动原生记录并重算候选摘要，确认对象检查仍会拒绝。"""
        schematic = kind == "SCH_ATTR"
        f = next(self.candidate.rglob("*.esch2" if schematic else "*.epcb2"))
        rows = f.read_text(encoding="utf-8").split("|\n")
        for i, row in enumerate(rows):
            if not row:
                continue
            prefix, body = row.split("||", 1)
            header = json.loads(prefix)
            if header["type"] == "DOCHEAD":
                current = json.loads(body)["docType"]
            if current != ("SCH_PAGE" if schematic else "PCB") or not body:
                continue
            item = json.loads(body)
            if header["type"] == kind.removeprefix("SCH_") and match(header["id"], item):
                item.update(delta)
                rows[i] = prefix + "||" + json.dumps(item, ensure_ascii=False, separators=(",", ":"))
                f.write_bytes("|\n".join(rows).encode())
                self.cfg["candidate_files"] = index(self.candidate)
                return
        self.fail("未定位到反例对象")

    def test_unlock(self):
        self.edit("COMPONENT", lambda k, obj: obj["locked"], locked=False)
        self.assertEqual(0, self.check("LOCKED_CHANGED")["summary"]["locked_count"])

    def test_locked_move(self):
        self.edit("COMPONENT", lambda k, obj: obj["locked"], x=98)
        self.check("LOCKED_CHANGED")

    def test_protected_line_width(self):
        self.edit("LINE", lambda k, obj: k in self.r["manual_lines"], width=3)
        self.assertEqual(19, self.check("LINE_CHANGED")["summary"]["manual_line_count"])

    def test_unapproved_reroute(self):
        self.edit("LINE", lambda k, obj: k not in self.r["manual_lines"], endY=21)
        self.check("ADDED_LINE")

    def test_board_text(self):
        self.edit("STRING", lambda k, obj: k in self.r["manual_text"], fontSize=4)
        self.assertEqual(1, self.check("TEXT_CHANGED")["summary"]["manual_text_count"])

    def test_pin_mark_must_follow(self):
        self.edit("STRING", lambda k, obj: k == self.r["pin_mark"], x=0)
        self.check("TEXT_CHANGED")

    def test_schematic_text(self):
        self.edit("SCH_ATTR", lambda k, obj: obj["key"] == "Value" and obj["valueVisible"], x=23)
        result = self.check("SCHEMATIC_CHANGED", "SCH_TEXT_CHANGED")
        self.assertEqual(9, result["summary"]["schematic_text_count"])

    def test_embedded_library_reordered(self):
        pcb = next(self.candidate.rglob("*.epcb2"))
        rows = pcb.read_bytes().split(b"|\n")
        indices = [i for i, row in enumerate(rows) if json.loads(row.split(b"||", 1)[0])["type"] == "ATTR"]
        first, second = indices[:2]
        rows[first], rows[second] = rows[second], rows[first]
        pcb.write_bytes(b"|\n".join(rows))
        self.cfg["candidate_files"] = index(self.candidate)
        self.check("LIBRARY_CHANGED")

    def test_new_line_cannot_reuse_a_library_or_page_id(self):
        pcb = next(self.candidate.rglob("*.epcb2"))
        rows = pcb.read_bytes().split(b"|\n")
        header, body = rows[-1].split(b"||", 1)
        self.assertEqual("LINE", json.loads(header)["type"])
        for kind, pattern in (("PIN", "*.epcb2"), ("PAD", "*.epcb2"), ("WIRE", "*.esch2")):
            with self.subTest(kind=kind):
                src = next((self.root / "baseline").rglob(pattern))
                heads = (json.loads(row.split(b"||", 1)[0]) for row in src.read_bytes().splitlines())
                uid = next(h["id"] for h in heads if h["type"] == kind)
                changed = dict(json.loads(header), id=uid)
                rows[-1] = json.dumps(changed, separators=(",", ":")).encode() + b"||" + body
                pcb.write_bytes(b"|\n".join(rows))
                self.cfg["candidate_files"] = index(self.candidate)
                self.check("ADDED_LINE")

    def test_permission_may_not_consume_a_protected_line(self):
        self.r["remove"].append(self.r["manual_lines"][0])
        self.check("NATIVE_SCOPE")

    def test_projection_uses_requested_shift(self):
        self.r["delta_mm"] = [6, 0]
        result = self.check("EDGE_CONFLICT")
        self.assertAlmostEqual(-.34, result["details"]["edge"]["gap_mm"])

    def test_modified_snapshot(self):
        next((self.root / "rollback").rglob("*.ecfg")).write_bytes(b"")
        result = self.check("ROLLBACK_DRIFT")
        self.assertFalse(result["rollback"]["verified"])
        self.assertNotEqual(result["rollback"]["baseline_sha256"], result["rollback"]["snapshot_sha256"])

    def test_added_file_in_current(self):
        (self.root / "current" / "extra.txt").write_bytes(b"edit")
        result = self.check("ORIGINAL_DRIFT")
        self.assertIn("extra.txt", result["findings"][0]["files"])

    def test_missing_sheet(self):
        next(self.candidate.rglob("*.esch2")).unlink()
        self.check("CANDIDATE_DRIFT")

    def test_stale_version(self):
        self.cfg["candidate"] = "unchanged"
        copytree(self.root / "baseline", self.root / "unchanged")
        self.cfg["candidate_files"] = self.cfg["baseline_files"]
        self.check("BOARD_VERSION")

    def test_invalid_manifest(self):
        for text in ('{"schema":"guard-v1","schema":"guard-v1"}',
                     '{"bad":NaN}', json.dumps(dict(self.cfg, current="/absolute")),
                     json.dumps(dict(self.cfg, rollback=self.cfg["current"])),
                     json.dumps(dict(self.cfg, request=dict(self.r, edge_mm=True)))):
            with self.subTest(text=text[:30]), self.assertRaises(ValueError):
                self.path.write_text(text, encoding="utf-8")
                guard.run(self.path)


if __name__ == "__main__":
    unittest.main()
