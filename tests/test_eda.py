"""Exercise the public reader with simulated subprocess results and no EDA install."""

import hashlib
import json
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from eda import read_board


BOARD = Path(__file__).resolve().parents[1] / "examples" / "demo.epcb2"
DATA = BOARD.read_bytes()
VERSION = "4.1.128.eafc08c8"
HELP = f"\r\nJLCEDA Pro {VERSION}\n\nUsage:\n".encode()


def _report(raw=DATA):
    count = raw.count(b"\n")
    return {
        "ok": True, "logs": [], "durationMs": 10,
        "value": {
            "ok": True, "problems": [],
            "input": {
                "kind": "file", "bytes": len(raw), "records": count,
                "bom": False, "crlf": False, "path": str(BOARD),
            },
            "docs": [{
                "index": 0, "uuid": "ac318e61e429ba72", "docType": "PCB",
                "records": count, "atoms": count - 1, "deleted": False, "startLine": 1,
            }],
            "summary": {"error": 0, "warning": 0, "info": 0, "byCode": {}},
        },
    }


def _process(stdout, code=0, stderr=b""):
    if isinstance(stdout, dict):
        stdout = json.dumps(stdout).encode()
    return subprocess.CompletedProcess([], code, stdout, stderr)


def _read(raw=DATA, report=None, after=None):
    reply = _report(raw) if report is None else report
    with patch.object(Path, "read_bytes", side_effect=[raw, raw if after is None else after]), \
            patch("eda.subprocess.run", side_effect=[_process(HELP), _process(reply)]):
        return read_board(BOARD)


class EdaReaderTests(unittest.TestCase):
    def test_demo_with_exact_cli_commands(self):
        cli = "path with space/lceda-pro.exe"
        with patch("eda.subprocess.run", side_effect=[_process(HELP), _process(_report())]) as run:
            result = read_board(BOARD, cli)
        self.assertEqual(result, {
            "parts": {"R1": "DEMO-R", "R2": "DEMO-R", "J1": "DEMO-J", "U1": "DEMO-U"},
            "sha256": "925a239b12c936303865a076181067fd0c6fe261a27329eb81fc9fe01f0e66f6",
            "cli_version": VERSION,
        })
        self.assertEqual([c.args[0] for c in run.call_args_list], [
            [cli, "--help"], [cli, "format", "validate", "--file", str(BOARD)],
        ])
        for call in run.call_args_list:
            self.assertGreater(call.kwargs["timeout"], 0)
            self.assertFalse(call.kwargs.get("shell"))

    def test_values_are_read_from_the_validated_input(self):
        raw = b"".join(DATA.splitlines(keepends=True)[:9])
        raw = raw.replace(b'"R1"', b'"LED18"').replace(b'"DEMO-R"', b'"00a-3/B"')
        result = _read(raw)
        self.assertEqual(result["parts"], {"LED18": "00a-3/B"})
        self.assertEqual(result["sha256"], hashlib.sha256(raw).hexdigest())

    def test_file_changes_or_disappears(self):
        with self.assertRaisesRegex(ValueError, "变化"):
            _read(after=DATA.replace(b"DEMO-R", b"DEMO-X"))
        with self.assertRaises(ValueError):
            _read(after=FileNotFoundError())
        with patch("eda._stamp", side_effect=[(1,), (2,)]), self.assertRaisesRegex(ValueError, "变化"):
            _read()

    def test_missing_file_or_wrong_extension(self):
        with patch("eda.subprocess.run") as run:
            for invalid in (BOARD.with_suffix(".txt"), BOARD.with_name("missing-demo.epcb2")):
                with self.subTest(path=invalid), self.assertRaises(ValueError):
                    read_board(invalid)
            run.assert_not_called()

    def test_cli_unavailable_unidentified_or_abnormal(self):
        for outcome in (
            [FileNotFoundError()], [PermissionError()], [_process(HELP, 1)],
            [_process(b"unknown CLI")], [_process(HELP), subprocess.TimeoutExpired("validate", 30)],
            [_process(HELP), _process(_report(), 1)],
            [_process(HELP), _process(_report(), stderr=b"unexpected warning")],
        ):
            with self.subTest(outcome=outcome), patch("eda.subprocess.run", side_effect=outcome), \
                    self.assertRaises(ValueError):
                read_board(BOARD)

    def test_bad_cli_json(self):
        valid = json.dumps(_report()).encode()
        for bad in (b"", b"[]", b"\xff", valid + valid, b'{"ok":false,' + valid[1:],
                    valid.replace(b'"durationMs": 10', b'"durationMs": NaN')):
            with self.subTest(reply=bad), self.assertRaises(ValueError):
                _read(report=bad)

    def test_error_conflicts_with_successful_report(self):
        report = _report()
        report["error"] = {"message": "unexpected failure"}
        with self.assertRaisesRegex(ValueError, "外层字段"):
            _read(report=report)

    def test_error_conflicts_with_successful_value(self):
        report = _report()
        report["value"]["error"] = {"message": "unexpected failure"}
        with self.assertRaisesRegex(ValueError, "value 字段"):
            _read(report=report)

    def test_each_cli_gate_is_required(self):
        for path, value in (
            ("ok", False), ("ok", 1), ("logs", ["problem"]), ("value.ok", False),
            ("durationMs", False), ("durationMs", -1),
            ("value.ok", "true"), ("value.problems", [{"severity": "error"}]),
            ("value.summary.error", 1), ("value.summary.error", False),
            ("value.summary.warning", 1), ("value.summary.info", 1),
            ("value.summary.byCode", {"INVALID": 1}), ("value.summary", None),
            ("value.input.path", "other.epcb2"), ("value.input.kind", "text"),
            ("value.input.bytes", len(DATA) - 1), ("value.input.records", 26),
            ("value.input.bom", True), ("value.input.crlf", True),
            ("value.docs.0.uuid", "1111111111111111"), ("value.docs.0.docType", "SCH"),
            ("value.docs.0.records", 28), ("value.docs.0.atoms", 25),
            ("value.docs.0.deleted", True), ("value.docs.0.deleted", 0),
            ("value.docs.0.startLine", 2), ("value.docs", []), ("value.docs", [{}, {}]),
        ):
            report = _report()
            keys = path.split(".")
            current = report
            for key in keys[:-1]:
                current = current[int(key) if key.isdigit() else key]
            current[keys[-1]] = value
            with self.subTest(path=path, value=value), self.assertRaises(ValueError):
                _read(report=report)

    def test_empty_truncated_or_multiple_documents(self):
        lines = DATA.splitlines(keepends=True)
        for raw in (b"", b"".join(lines[:3]), b"".join(lines[:-1]), DATA[:-1], DATA + DATA,
                    DATA.replace(b"|\n", b"|\r\n"), b"\xef\xbb\xbf" + DATA,
                    DATA.replace(b"||", b":", 1), DATA.replace(b"|\n", b"\n", 1)):
            with self.subTest(length=len(raw)), self.assertRaises(ValueError):
                _read(raw)

    def assert_rejected_changes(self, changes):
        # Even a nominally clean CLI report must not bypass assembly semantics.
        for original, replacement in changes:
            raw = DATA.replace(original, replacement, 1)
            with self.subTest(original=original, replacement=replacement):
                self.assertNotEqual(raw, DATA)
                with self.assertRaises(ValueError):
                    _read(raw)

    def test_history_deletion_and_ambiguity(self):
        self.assert_rejected_changes([
            (b'"ticket":1}', b'"ticket":true}'),
            (b'"ticket":4', b'"ticket":3'),
            (b'"ticket":6', b'"ticket":6,"deleted":true'),
            (b'"docType":"PCB"', b'"docType":"PCB","version":"old"'),
            (b'"COMPONENT"', b'"EDIT_HEAD"'),
            (b'"COMPONENT"', b'"DOCHEAD"'),
            (b'"parent":""', b'"parent":"ac318e61e429ba72"'),
            (b'"groupId":0', b'"groupId":0,"variant":1'),
            (b'"Devices":"[]"', b'"Devices":"[{}]"'),
            (b'"key":"Designator"', b'"key":"ignored","key":"Designator"'),
            (b'"value":"R1"', b'"value":"R1","deleted":true'),
            (b'"ac318e61e429ba72"', b'"d605694ff80bb651"'),
            (b'"id":"41a2b1172cffca70"', b'"id":"3e2f443293ec9887"'),
            (b'41a2b1172cffca70ac0002', b'41a2b1172cffca70ac0001'),
            (b'"parentId":"41a2b1172cffca70"', b'"parentId":"3e2f443293ec9887"'),
            (b'41a2b1172cffca70ac0001', b'3e2f443293ec9887ac0001'),
            (br'\"PAD_NET\",\"41a2b1172cffca70\"', br'\"PAD_NET\",\"3e2f443293ec9887\"'),
        ])

    def test_missing_or_conflicting_assembly_attributes(self):
        self.assert_rejected_changes([
            (b'"key":"Designator",', b""),
            (b'"key":"EMR_Part"', b'"key":"Designator"'),
            (b'"key":"EMR_Part"', b'"key":"Manufacturer Part"'),
            (b'"value":"R2"', b'"value":"R1"'),
            (b'"value":"R2"', b'"value":"r1"'),
            (b'"value":"R2"', b'"value":" R2"'),
            (b'"value":"R2"', b'"value":null'),
            (b'"value":"DEMO-R"', b'"value":""'),
            (b'"value":"DEMO-R"', b'"value":"Dnp"'),
            (b'"value":"DEMO-R"', b'"value":"DEMO-R "'),
            (b'"EMR_Fitted","value":"yes"', b'"EMR_Fitted","value":"no"'),
            (b'"Add into BOM","value":"yes"', b'"Add into BOM","value":"no"'),
        ])


if __name__ == "__main__":
    unittest.main()
