"""Check dispatch without a geometry installation. Real CAM cases run separately."""
from contextlib import redirect_stdout
from decimal import Decimal
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import emr
from emrgeo import review


def invoke(*args):
    out = StringIO()
    with redirect_stdout(out):
        code = emr.main(list(args))
    return code, json.loads(out.getvalue())


class CurrentEntryTests(unittest.TestCase):
    def test_requires_one_sidecar_and_full_inspect(self):
        for args in (("inspect", "i", "--current", "a"),
                     ("inspect", "i", "--full", "--current", "a", "--current", "b"),
                     ("inspect", "i", "--full", "--curr", "a"),
                     ("compare", "i", "j", "--full", "--current", "a"),
                     ("plan", "p", "--current", "a")):
            with self.subTest(args=args), patch.object(review, "_run") as run:
                code, result = invoke(*args)
                self.assertEqual((code, result["检查结果"]), (2, "错误"))
                run.assert_not_called()

    def test_original_path_does_not_import_the_model(self):
        report = {"status": "pass", "stages": {}}
        with patch.dict(sys.modules, {"current": None}), patch.object(
                review, "inspect", return_value=report) as inspect:
            code, result = invoke("inspect", "manifest", "--full")
            self.assertEqual((code, result["stages"]), (0, {}))
            inspect.assert_called_once_with(Path("manifest"), full=True)

    def inspect_with(self, base, model, payload=b"{}"):
        strict = {"raw_drc": {"save": {"drc": ["original"] if base == "fail" else []}}}
        report = {"status": base, "stages": {"intake": strict}, "revision": "r",
                  "release": False, "complete": base != "unknown"}
        context = {"board": object(), "cam": object()}
        check = Mock(return_value={"status": model, "release": False, "issues": []})
        with patch.object(review, "_run", return_value=(report, context)) as run, \
             patch.dict(sys.modules, {"current": SimpleNamespace(evaluate=check)}), \
             patch.object(Path, "read_bytes", side_effect=[b'{"schema":"inspect-v1"}', payload]) as read:
            code, result = invoke("inspect", "manifest", "--full", "--current", "table")
            run.assert_called_once_with(Path("manifest"), full=True)
            self.assertEqual(read.call_count, 2)
        self.assertEqual(result["stages"]["intake"], strict)
        self.assertFalse(result["release"])
        stage = result["stages"]["current"]
        self.assertEqual(stage["input_sha256"], sha256(payload).hexdigest())
        if code == 2:
            check.assert_not_called()
            self.assertEqual(stage["issues"][0]["code"], "INPUT_ERROR")
            self.assertEqual(result["issues"], stage["issues"])
        else:
            check.assert_called_once()
            data, used, source = check.call_args.args
            self.assertIs(used, context)
            self.assertIs(source, report)
            self.assertEqual(data, json.loads(payload, parse_float=Decimal))
        return code, result["status"], result["complete"]

    def test_one_snapshot_and_worst_verdict(self):
        for base, model, expected in (
                ("pass", "pass", (0, "pass", True)),
                ("warn", "pass", (0, "warn", True)),
                ("pass", "fail", (1, "fail", True)),
                ("fail", "pass", (1, "fail", True)),
                ("unknown", "pass", (1, "unknown", False)),
                ("warn", "unknown", (1, "unknown", False)),
                ("fail", "unknown", (1, "fail", False)),
                ("unknown", "fail", (1, "fail", False))):
            with self.subTest(base=base, model=model):
                raw = b'\xef\xbb\xbf{"load_mA":1000.0000000000000001}'
                self.assertEqual(self.inspect_with(base, model, raw), expected)

    def test_bad_sidecar_does_not_erase_strict_findings(self):
        for raw in (b'{"via_uohm":{"v1":7,"v1":6}}', b'{"v":NaN}', b'{"v":Infinity}',
                    b'{} {}', b'\xff'):
            with self.subTest(raw=raw):
                self.assertEqual(self.inspect_with("fail", "pass", raw), (2, "fail", False))
                self.assertEqual(self.inspect_with("pass", "pass", raw), (2, "unknown", False))
