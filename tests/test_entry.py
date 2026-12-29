"""Offline dispatch and comparison invariants, including the no-dependency path."""
from contextlib import redirect_stdout
from hashlib import sha256
from importlib.util import find_spec
from io import StringIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import emr
from emrgeo import review


def cli(*args):
    out = StringIO()
    with redirect_stdout(out):
        code = emr.main(list(args))
    return code, json.loads(out.getvalue())


class EntryTests(unittest.TestCase):
    def test_no_geometric_dependencies(self):
        with patch.dict(sys.modules, {"numpy": None, "shapely": None}):
            for command in (("inspect", "one"), ("compare", "one", "two")):
                code, result = cli(*command)
                self.assertEqual(code, 2)
                self.assertIn("Shapely", result["原因"])
                self.assertIn("NumPy", result["原因"])
                self.assertIn("requirements-geometry.txt", result["原因"])
            sample = Path(__file__).resolve().parents[1] / "examples" / "ready.json"
            self.assertEqual(cli("plan", str(sample))[0], 0)

    def test_offline_check_cannot_call_the_live_reader(self):
        data = {"schema": "plan-v2", "revision": "r1", "bom": {"R01": "001-A"}}
        evaluate = Mock(return_value={"费用状态": "通过"})
        reconcile = Mock(return_value={"判定": "通过", "版次": "r1"})
        modules = {"planner": SimpleNamespace(evaluate=evaluate), "eda": None, "numpy": None,
                   "exports": SimpleNamespace(reconcile=reconcile), "shapely": None}
        with patch.dict(sys.modules, modules), patch.object(Path, "read_text", return_value=json.dumps(data)):
            args = "check", "cost.json", "--project", "board.eprj3"
            code, out = cli(*args)
            self.assertEqual((code, out["检查结果"]), (0, "通过"))
            evaluate.assert_called_once_with(data)
            reconcile.assert_called_once_with(data["bom"], Path("board.eprj3"))
            reconcile.return_value = {"判定": "不符"}
            self.assertEqual(cli(*args)[0], 1)
            evaluate.return_value = {"费用状态": "未通过"}
            reconcile.return_value = {"判定": "通过", "版次": "r1"}
            self.assertEqual(cli(*args)[0], 1)
            self.assertEqual(cli(*args, "--pcb", "board.epcb2")[0], 2)
            self.assertEqual(cli(*args, "--cli", "tool")[0], 2)
            self.assertEqual(cli(*args, "--full")[0], 2)

    def test_same_bom_different_revision(self):
        examples = Path(__file__).resolve().parents[1] / "examples"
        project = examples / "M" / "native" / "project" / "project.eprj3"
        good = cli("check", str(examples / "plans" / "M.json"), "--project", str(project))
        self.assertEqual(good[0], 0, good[1])
        code, out = cli("check", str(examples / "plans" / "A.json"), "--project", str(project))
        self.assertEqual(code, 1)
        result = out["板图对账"]
        self.assertEqual((result["计划版次"], result["版次"], result["判定"]), ("A", "M", "不符"))
        self.assertIn("版次", result["问题"][-1])

    def test_project_also_checks_revision_on_legacy_plans(self):
        examples = Path(__file__).resolve().parents[1] / "examples"
        reconcile = Mock(return_value={"判定": "通过", "版次": "different"})
        with patch.dict(sys.modules, {"exports": SimpleNamespace(reconcile=reconcile)}):
            code, out = cli("check", str(examples / "ready.json"), "--project", "board.eprj3")
        self.assertEqual(code, 1)
        self.assertEqual(out["板图对账"]["计划版次"], "SIM-A")
        self.assertEqual(out["板图对账"]["版次"], "different")

    @unittest.skipUnless(find_spec("shapely") and find_spec("numpy"), "需要几何依赖")
    def test_incremental_examples_from_their_bound_exports(self):
        examples = Path(__file__).resolve().parents[1] / "examples"
        old, moved, variant = (str(examples / rev / "inspect.json") for rev in ("A", "M", "B"))
        code, result = cli("compare", old, moved)
        self.assertEqual((code, result["relation"]), (0, "direct"))
        changes = result["changes"]
        self.assertEqual(changes["components"]["updated"]["J1"]["x_mm"]["delta"], 2.54)
        self.assertEqual(changes["tracks"]["same_geometry"], 20)
        self.assertAlmostEqual(changes["tracks"]["min_trace_gap_mm"]["before"], 0.605096680)
        self.assertAlmostEqual(changes["tracks"]["min_trace_gap_mm"]["after"], 0.370277724)
        code, result = cli("compare", moved, variant)
        self.assertEqual((code, result["relation"]), (0, "direct"))
        self.assertEqual(result["changes"]["tracks"]["same_geometry"], 37)
        self.assertEqual(result["changes"]["metrics"]["assembly"]["paste_windows"]["delta"], -4)

    def test_guard_and_fit_dispatch_and_bad_outputs(self):
        for name in ("guard", "fit"):
            run = Mock(return_value={"status": "pass", "checks": []})
            with patch.dict(sys.modules, {name: SimpleNamespace(run=run), "numpy": None, "shapely": None}):
                code, result = cli(name, "input.json")
                self.assertEqual((code, result["命令"], result["checks"]), (0, name, []))
                run.assert_called_once_with(Path("input.json"))
                for status, expected in (("warn", 0), ("fail", 1), ("unknown", 1), ("missing", 2)):
                    run.return_value = {"status": status}
                    self.assertEqual(cli(name, "input.json")[0], expected)
                run.return_value = {"status": "pass", "distance": float("inf")}
                self.assertEqual(cli(name, "input.json")[0], 2)


def file_hash(folder, name, data):
    content = json.dumps(data).encode()
    (folder / name).write_bytes(content)
    return sha256(content).hexdigest()


def stage(**summary):
    return {"status": "pass", "summary": summary, "findings": [], "details": [1]}


def fixture(folder, rev, delivery, parent=None, *, uid="same"):
    native = folder / rev
    native.mkdir(exist_ok=True)
    rb = {"board": {"uuid": uid}, "active": {"uuid": "pcb"}, "info": {"uuid": "schematic"}}
    proof = {"files": {"readback.json": file_hash(native, "readback.json", rb)},
             "case": rev, "version": "example", "reopen": {"project": {"file": rev}},
             "parent": parent, "parent_project": {"file": parent} if parent else None}
    spec = {"board": "meter", "revision": rev, "units": "mm", "schema": "fixture",
            "proof_sha256": file_hash(native, "proof.json", proof)}
    board = {"units": "mm", "layers": 2, "rules": {"clearance": 0.2}, "pairs": [],
             "components": [{"ref": "X1", "x": 4.25 if delivery else 4, "y": 2, "fit": not delivery}],
             "tracks": [{"net": "P", "layer": 1, "w": 0.2, "a": [0, 0], "b": [1, 0]},
                        {"net": "P", "layer": 1, "w": 0.2, "a": [1, 0], "b": [0, 0]}]}
    if delivery:
        board["tracks"][0]["b"] = [2, 0]
    receipt = stage(save_count=0, reopen_count=0, ratlines=0, drc_count=0)
    receipt["raw_drc"] = {k: {"schStrict": True, "pcbStrict": True, "drc": [], "schDrc": [],
                              "ratlines": {"items": [], "total": 0, "hasMore": False}}
                          for k in ("save", "reopen")}
    return {"spec": spec, "board": board, "profile": {}, "native": native}, receipt


class ComparisonTests(unittest.TestCase):
    def setUp(self):
        workspace = TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.base = Path(workspace.name)
        self.before = fixture(self.base, "one", False)
        self.after = fixture(self.base, "two", True, "one")

        def metal(ctx):
            ctx["cam"] = {"post_drill": True}
            return stage(connected=2, opens=0, shorts=0)

        def assembly(ctx):
            self.assertTrue(ctx["cam"]["post_drill"])
            return stage(paste_windows=2 * int(ctx["board"]["components"][0]["fit"]))

        self.loader = Mock(side_effect=lambda path: self.before if path.name == "old" else self.after)
        self.checks = {"metal": metal, "assembly": assembly, "signals": lambda ctx: stage()}
        engines = patch.object(review, "_engines", return_value=(self.loader, self.checks, {}))
        engines.start()
        self.addCleanup(engines.stop)

    def test_compares_movement_assembly_and_reversed_duplicate_segments(self):
        code, result = cli("compare", "old", "new")
        self.assertEqual(code, 0)
        self.assertEqual(self.loader.call_count, 2)
        self.assertTrue(result["comparable"])
        self.assertEqual(result["relation"], "direct")
        changes = result["changes"]
        self.assertEqual(changes["components"]["updated"]["X1"]["x_mm"]["delta"], 0.25)
        self.assertEqual(changes["tracks"]["same_geometry"], 1)
        self.assertEqual(changes["tracks"]["length_mm"]["delta"], 1)
        self.assertEqual(changes["metrics"]["assembly"]["paste_windows"]["delta"], -2)
        self.assertNotIn("details", result["before"]["stages"]["metal"])
        self.assertEqual(cli("compare", "new", "old", "--full")[1]["relation"], "reverse")
        self.assertEqual(cli("inspect", "new", "--full")[1]["stages"]["metal"]["details"], [1])

    def test_version_gap_is_not_a_direct_edit(self):
        self.after = fixture(self.base, "three", True, "two")
        code, result = cli("compare", "old", "new")
        self.assertEqual((code, result["relation"]), (0, "unverified"))
        self.assertIn("父子", result["note"])

    def test_blocks_different_identity_policy_or_claimed_parent(self):
        self.after = fixture(self.base, "two", True, "one", uid="unrelated")
        code, result = cli("compare", "old", "new")
        self.assertEqual(code, 1)
        self.assertIn("documents", result["incomparable_fields"])
        self.assertIsNone(result["changes"])
        self.after = fixture(self.base, "two", True, "one")
        self.after[0]["profile"]["window_mm"] = 0.4
        self.assertIn("profile", cli("compare", "old", "new")[1]["incomparable_fields"])
        self.after[0]["profile"].clear()
        path = self.after[0]["native"]
        proof = json.loads((path / "proof.json").read_bytes())
        proof["parent_project"] = {"file": "different"}
        self.after[0]["spec"]["proof_sha256"] = file_hash(path, "proof.json", proof)
        self.assertIn("parent_project", cli("compare", "old", "new")[1]["incomparable_fields"])

    def test_preserves_strict_failure_and_other_measurements(self):
        raw = self.after[1]["raw_drc"]["save"]
        raw.update(pcbStrict=False, drc=[{"code": "sample", "details": ["x"]}])
        self.after[1]["summary"]["save_count"] = 1
        code, report = cli("inspect", "new")
        self.assertEqual((code, report["status"], report["complete"]), (1, "fail", True))
        self.assertEqual(report["stages"]["intake"]["raw_drc"]["save"], raw)
        self.assertEqual(report["stages"]["metal"]["summary"]["connected"], 2)
        self.checks["metal"] = Mock(side_effect=ValueError("unreadable copper"))
        code, report = cli("inspect", "new")
        self.assertEqual((code, report["status"], report["complete"]), (1, "fail", False))
        self.assertEqual(report["stages"]["intake"]["raw_drc"]["save"], raw)
        self.assertEqual(report["stages"]["assembly"]["status"], "unknown")
        self.assertIsNone(cli("compare", "old", "new")[1]["changes"])

    def test_missing_strict_record_fails_closed(self):
        del self.after[1]["raw_drc"]["reopen"]
        self.assertEqual(cli("inspect", "new")[0], 2)

    def test_untrusted_export_never_enters_deltas(self):
        self.after[1].update(status="fail", findings=[{"code": "INTAKE_DIGEST", "message": "mismatch"}])
        code, result = cli("compare", "old", "new")
        self.assertEqual((code, result["comparable"]), (1, False))
        self.assertIn("after_evidence", result["incomparable_fields"])
        self.assertIsNone(result["changes"])


if __name__ == "__main__":
    unittest.main()

