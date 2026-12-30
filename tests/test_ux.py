"""End-to-end tests against actual command output. EDA calls are always stubbed."""

from contextlib import redirect_stdout
from copy import deepcopy
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import doctor
import emr


ROOT = Path(__file__).resolve().parents[1]
EX = ROOT / "examples"


def invoke(*args):
    stream = StringIO()
    with redirect_stdout(stream):
        code = emr.main(list(map(str, args)))
    return code, json.loads(stream.getvalue())


def original(*args):
    code, data = invoke(*args)
    if code not in (0, 1):
        raise AssertionError(data)
    return data


class DoctorTests(unittest.TestCase):
    def test_cli_offline_no_bom(self):
        result = subprocess.run([sys.executable, "-B", "-S", str(ROOT / "emr.py"), "doctor", "--no-eda"],
                                capture_output=True, check=True)
        data = json.loads(result.stdout.decode("utf-8"))
        self.assertEqual(data["命令"], "doctor")
        self.assertEqual(data["encoding"]["stdout"], "utf-8")
        self.assertGreaterEqual(data["elapsed_s"], 0)
        self.assertIn("system_code_page", data["encoding"])
        self.assertIs(data["python"]["supported"], True)

    def test_no_eda_never_launches(self):
        with patch("eda._run") as run:
            code, data = invoke("doctor", "--no-eda")
            self.assertEqual(code, 0)
            self.assertEqual(data["eda"]["status"], "skipped")
            run.assert_not_called()

    def test_conflicting_modes(self):
        with patch("eda._run") as run:
            self.assertEqual(invoke("doctor", "--cli", "sample", "--no-eda")[0], 2)
            run.assert_not_called()

    def test_empty_cli(self):
        with patch("eda._run") as run:
            self.assertEqual(invoke("doctor", "--cli", " ")[0], 2)
            run.assert_not_called()

    def test_valid_version_only(self):
        with patch("eda._run", return_value="JLCEDA Pro 4.1.128.eafc08c8\r\nUsage") as run:
            code, data = invoke("doctor", "--cli", "simulator")
            run.assert_called_once_with("simulator", "--help")
            self.assertEqual((code, data["eda"]["version"]), (0, "4.1.128.eafc08c8"))
            self.assertIs(data["release"], False)

    def test_wrong_banner(self):
        with patch("eda._run", return_value="Other 4.1.128"):
            code, data = invoke("doctor")
            self.assertEqual(code, 1)
            self.assertIsNone(data["eda"]["version"])

    def test_missing_cli_recovery(self):
        with patch("eda._run", side_effect=ValueError("private detail")):
            code, data = invoke("doctor")
            self.assertEqual(code, 1)
            self.assertIn("--cli", data["eda"]["提示"])
            self.assertNotIn("private detail", str(data))

    def test_missing_core(self):
        with patch.dict(doctor._CORE, {"plan": ("nonexistent_emr_entry.run",)}):
            code, data = invoke("doctor", "--no-eda")
            self.assertEqual((code, data["core"]["plan"]["status"]), (1, "fail"))
            self.assertEqual(data["core"]["guard"]["status"], "pass")

    def test_missing_optional_dependencies(self):
        with patch.dict(sys.modules, {"numpy": None, "shapely": None}):
            code, data = invoke("doctor", "--no-eda")
            self.assertEqual(code, 0)
            self.assertFalse(data["geometry"]["available"])
            self.assertIn("requirements-geometry", data["geometry"]["提示"])

    def test_engine_versions(self):
        with patch("doctor.import_module", side_effect=lambda name: type("Version", (), {
                "__version__": doctor._PIN[name]})), patch("emrgeo.review._engines", return_value=()):
            result = doctor._geometry()
            self.assertEqual(result["status"], "pass")
            self.assertEqual(result["packages"]["numpy"]["version"], "2.3.5")


class OutputCase(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "原报.json"
        self.output = self.root / "验收结果.html"

    def render(self, data, *extra):
        self.source.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return invoke("report", "--" + data["命令"], self.source, *extra, "--output", self.output)

    def reject(self, data, *extra):
        self.assertEqual(self.render(data, *extra)[0], 2)
        self.assertFalse(self.output.exists())

    def page(self):
        return self.output.read_text(encoding="utf-8")


class ReportTests(OutputCase):
    @classmethod
    def setUpClass(cls):
        cls.plan = original("plan", EX / "ready.json")
        cls.fit = original("fit", EX / "fit/side.json")
        cls.guard = original("guard", EX / "guard/move.json")

    def test_plan_limits_and_scope(self):
        code, result = self.render(self.plan)
        self.assertEqual(code, 0)
        self.assertIn("含板合计 24.07 元", self.page())
        self.assertIn("含板预算与其他外部约束须另核", self.page())
        self.assertIn("inspect", result["未提供"])
        self.assertIs(result["release"], False)
        self.assertEqual(result["html_sha256"], sha256(self.output.read_bytes()).hexdigest())
        self.assertTrue(self.output.read_bytes().startswith(b"<!doctype html>"))
        self.assertNotIn(str(self.root), self.page())

    def test_plan_help(self):
        result = subprocess.run([sys.executable, "-B", str(ROOT / "emr.py"), "plan", "--help"],
                                capture_output=True, check=True)
        self.assertIn("含板合计", result.stdout.decode("utf-8"))

    def test_plan_null_does_not_become_zero(self):
        plan = original("plan", EX / "plans/WU.json")
        self.assertEqual(self.render(plan)[0], 1)
        self.assertIn("含板待核", self.page())
        self.assertNotIn("含板合计 0.00", self.page())

    def test_plan_rejects_forged_pass(self):
        data = deepcopy(self.plan)
        data["单套净用"]["金额"] = None
        self.reject(data)

    def test_missing_shipping(self):
        self.reject(dict(self.plan, 运费合计=None))

    def test_inconsistent_first_cost(self):
        self.reject(dict(self.plan, 运费合计=self.plan["运费合计"] + 1))

    def test_plan_delivered(self):
        self.assertEqual(self.render(original("plan", EX / "delivery/ready.json"))[0], 0)
        self.assertIn("交付模型", self.page())

    def test_guard_original(self):
        self.assertEqual(self.render(self.guard)[0], 0)
        self.assertIn("原件相符", self.page())

    def test_guard_lock_refusal(self):
        self.assertEqual(self.render(original("guard", EX / "guard/WPT-conflict.json"))[0], 1)
        self.assertIn("LOCK_CONFLICT", self.page())

    def test_guard_missing_rollback_proof(self):
        data = deepcopy(self.guard)
        data["rollback"]["verified"] = None
        self.reject(data)

    def test_missing_snapshot_digest(self):
        data = deepcopy(self.guard)
        data["rollback"]["snapshot_sha256"] = None
        self.reject(data)

    def test_fit_aligned_but_gap_insufficient(self):
        data = json.loads((EX / "fit/side.json").read_bytes())
        data["opening"]["size"] = [10, 4]
        self.source.write_text(json.dumps(data), encoding="utf-8")
        result = original("fit", self.source)
        self.assertTrue(result["checks"][0]["aligned"])
        self.assertEqual(self.render(result)[0], 1)
        for text in ("偏移合格", "净隙不足", "净隙余量为 0 mm", "<td>0.1</td>"):
            self.assertIn(text, self.page())

    def test_unknown_height(self):
        self.assertEqual(self.render(original("fit", EX / "fit/unknown.json"))[0], 1)
        self.assertIn("未核完", self.page())
        self.assertIn("unknown_height", self.page())

    def test_mount(self):
        self.assertEqual(self.render(original("fit", EX / "fit/mounts.json"))[0], 0)
        self.assertIn("mount", self.page())

    def test_fit_invalid_null(self):
        data = deepcopy(self.fit)
        data["checks"][0]["gap"] = None
        self.reject(data)

    def test_fit_pass_requires_offset(self):
        for key, value in (("aligned", None), ("offset", None), ("shortfall", None), ("shortfall", -2)):
            with self.subTest(field=key, value=value):
                data = deepcopy(self.fit)
                data["checks"][0][key] = value
                self.reject(data)

    def test_fit_contradiction(self):
        data = deepcopy(self.fit)
        data["summary"]["fail"] = 1
        self.reject(data)

    def test_empty_inputs(self):
        self.assertEqual(invoke("report", "--output", self.output)[0], 2)
        self.assertFalse(self.output.exists())

    def test_wrong_input_kind(self):
        self.reject(dict(self.fit, 命令="guard"))

    def test_original_manifest_not_report(self):
        self.assertEqual(invoke("report", "--plan", EX / "ready.json", "--output", self.output)[0], 2)

    def test_missing_path(self):
        code, error = invoke("report", "--fit", self.source, "--output", self.output)
        self.assertEqual(code, 2)
        self.assertNotIn(str(self.root), str(error))

    def test_repeated_plan(self):
        self.reject(self.plan, "--plan", self.source)

    def test_no_input_overwrite(self):
        self.source = self.output
        self.assertEqual(self.render(self.plan)[0], 2)
        self.assertEqual(json.loads(self.output.read_bytes()), self.plan)

    def test_no_output_overwrite(self):
        self.output.write_bytes(b"keep")
        self.assertEqual(self.render(self.plan)[0], 2)
        self.assertEqual(self.output.read_bytes(), b"keep")

    def test_no_output_wrong_extension(self):
        self.output = self.output.with_suffix(".txt")
        self.reject(self.plan)

    def test_duplicate_keys(self):
        self.source.write_text('{"版本":null,' + json.dumps(self.plan)[1:], encoding="utf-8")
        self.assertEqual(invoke("report", "--plan", self.source, "--output", self.output)[0], 2)

    def test_nonfinite(self):
        self.reject(dict(self.plan, extra=float("inf")))

    def test_html_injection(self):
        data = dict(self.plan, 费用依据='<img onerror="bad">')
        self.assertEqual(self.render(data)[0], 0)
        self.assertNotIn("<img", self.page())
        self.assertIn("&lt;img", self.page())
        self.assertIn("default-src 'none'", self.page())

    def test_absolute_paths(self):
        data = dict(self.plan, 费用依据="Q:" + "\\secret\\record", 版本="/tmp/secret")
        self.assertEqual(self.render(data)[0], 0)
        self.assertNotIn("secret", self.page())

    def test_both_supplied_drawings(self):
        code, data = self.render(self.plan, "--svg", ROOT / "docs/variants.svg",
                                 "--svg", EX / "worklight/cam/worklight.svg")
        self.assertEqual((code, data["图数"]), (0, 2))
        page = self.page()
        self.assertEqual(page.count("<svg "), 2)
        self.assertIn('href="#emr2-plate-WD"', page)
        self.assertIn('id="emr2-plate-WD"', page)
        self.assertNotIn("http:", page)
        self.assertNotIn("<script", page)

    def bad_svg(self, body):
        file = self.root / "image.svg"
        file.write_text('<svg viewBox="0 0 1 1">' + body + '</svg>', encoding="utf-8")
        self.reject(self.plan, "--svg", file)

    def test_svg_script(self):
        self.bad_svg("<script>bad()</script>")

    def test_svg_events(self):
        self.bad_svg('<rect onload="bad()"/>')

    def test_svg_external_reference(self):
        self.bad_svg('<use href="//example.invalid/x"/>')

    def test_svg_style_url(self):
        self.bad_svg('<rect fill="url(bad)"/>')

    def test_svg_escaped_url(self):
        self.bad_svg('<use href="&#47;&#47;example.invalid"/>')

    def test_svg_local_path(self):
        self.bad_svg('<text>file:///sample</text>')

    def test_svg_recursion(self):
        self.bad_svg('<g id="a"><use href="#a"/></g>')


class ManufacturingTests(OutputCase):
    @classmethod
    def setUpClass(cls):
        cls.good = original("inspect", EX / "B/inspect.json")
        cls.bad = original("inspect", EX / "WU/inspect.json", "--full")
        cls.delta = original("compare", EX / "A/inspect.json", EX / "M/inspect.json")

    def test_good_compact(self):
        self.assertEqual(self.render(self.good)[0], 0)
        self.assertIn("残膏 0 窗", self.page())

    def test_residue_and_process(self):
        self.assertEqual(self.render(self.bad)[0], 1)
        for value in ("残膏 7 窗", "WP_J1_PROCESS", "DNP_PASTE", "WP_MASK_RADIAL", "G36_G01", "12.053"):
            self.assertIn(value, self.page())

    def test_missing_paste_count(self):
        data = deepcopy(self.good)
        del data["stages"]["assembly"]["summary"]["paste_top_windows"]
        self.reject(data)

    def test_empty_paste_count(self):
        data = deepcopy(self.good)
        data["stages"]["assembly"]["summary"]["paste_top_windows"] = None
        self.reject(data)

    def test_null_dnp_count(self):
        data = deepcopy(self.good)
        data["stages"]["assembly"]["summary"]["dnp_paste_windows"] = None
        self.reject(data)

    def test_strict_missing(self):
        data = deepcopy(self.good)
        data["stages"]["intake"]["raw_drc"]["save"]["pcbStrict"] = None
        self.reject(data)

    def test_strict_counts(self):
        for key, value in (("drc_count", None), ("ratlines", 1), ("drc_count", 1)):
            with self.subTest(field=key, value=value):
                data = deepcopy(self.good)
                data["stages"]["intake"]["summary"][key] = value
                self.reject(data)

    def test_short_present(self):
        data = deepcopy(self.good)
        data["stages"]["metal"]["summary"]["shorts"] = 1
        self.reject(data)

    def test_stage_release_flag(self):
        data = deepcopy(self.good)
        data["stages"]["intake"]["release"] = True
        self.reject(data)

    def test_no_scope(self):
        self.reject(dict(self.good, scope=None))

    def test_silent_missing_issues(self):
        self.reject(dict(self.bad, issues=[]))

    def test_good_compare(self):
        self.assertEqual(self.render(self.delta)[0], 0)
        self.assertIn("器件变化", self.page())

    def test_incomparable(self):
        data = original("compare", EX / "WM/inspect.json", EX / "WU/inspect.json", "--full")
        self.assertEqual(self.render(data)[0], 1)
        self.assertIn("不可比", self.page())
        self.assertIn("after_evidence", self.page())

    def test_compare_unknown(self):
        self.reject(dict(self.delta, comparable=None))

    def test_compare_no_relation(self):
        self.reject(dict(self.delta, relation=""))

    def test_compare_missing_update(self):
        data = deepcopy(self.delta)
        data["changes"]["components"]["updated"] = None
        self.reject(data)
