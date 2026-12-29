"""Round-trip the captured files and test disagreements after recomputing digests."""
from hashlib import sha256
import json
from pathlib import Path
import shutil
import tempfile
import unittest

from emrgeo.intake import load

try:
    from shapely import union_all
except ImportError:
    union_all = None


EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False), encoding="utf-8")


class Captures(unittest.TestCase):
    def test_relocated_examples(self):
        for name, fitted, dnp in (("A", 4, []), ("M", 4, []), ("B", 2, ["R1", "R2"])):
            with self.subTest(name=name):
                path = EXAMPLES / name / "inspect.json"
                ctx, report = load(path)
                self.assertEqual(report["status"], "pass", report["findings"])
                self.assertEqual(ctx["root"], path.parent)
                self.assertEqual(ctx["archive_sha256"], digest(ctx["archive"]))
                self.assertEqual(report["placement"]["dnp"], dnp)
                self.assertEqual(report["placement"]["contacts"], ["J1"])
                self.assertEqual(len(report["placement"]["raw"]), 5)
                self.assertEqual(report["summary"]["fitted"], fitted)
                for stage in ("save", "reopen"):
                    raw = report["raw_drc"][stage]
                    self.assertEqual((raw["drc"], raw["schDrc"], raw["ratlines"]["total"]), ([], [], 0))

    @unittest.skipIf(union_all is None, "四层几何检查需 Shapely 2 和 NumPy")
    def test_multilayer(self):
        ctx, report = load(EXAMPLES / "M4/inspect.json")
        self.assertEqual(report["status"], "pass", report["findings"])
        self.assertEqual(ctx["board"]["layers"], 4)
        self.assertEqual(report["summary"]["pads"], 247)
        self.assertEqual(report["summary"]["fitted"], 14)
        self.assertEqual(report["placement"]["max_abs_error_mm"]["mm"], 0)
        self.assertLessEqual(report["placement"]["max_abs_error_mm"]["mil"], 0.00127)


class Disagreements(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name) / "moved"
        shutil.copytree(EXAMPLES / "B", root)
        self.spec = root / "inspect.json"
        self.native = root / "native"
        self.proof = self.native / "proof.json"
        self.rb = self.native / "readback.json"
        self.saved = self.native / "evidence/save.json"

    def refresh(self, name=None, key=None):
        """Simulate a new bundle including revised size and SHA256, in a copy only."""
        proof = read(self.proof)
        if name is not None:
            file = self.native / name
            proof["files"][name] = digest(file)
            if key:
                rb = read(self.rb)
                entry, = [f for f in rb["files"] if f["key"] == key]
                entry.update(sha256=digest(file), size=file.stat().st_size, prefix=file.read_bytes()[:8].hex())
                write(self.rb, rb)
        proof["files"]["readback.json"] = digest(self.rb)
        write(self.proof, proof)
        write(self.spec, {**read(self.spec), "proof_sha256": digest(self.proof)})

    def failure(self, *codes):
        ctx, report = load(self.spec)
        self.assertEqual(report["status"], "fail")
        self.assertEqual({row["code"] for row in report["findings"]}, set(codes))
        self.assertEqual(ctx["archive_sha256"], digest(ctx["archive"]))
        return report

    def test_mixed_cam_and_rehashed_cam(self):
        path = self.native / "gerber.zip"
        shutil.copyfile(EXAMPLES / "A/native/gerber.zip", path)
        self.failure("INTAKE_DIGEST", "INTAKE_EXPORT", "INTAKE_CAM")
        self.refresh("gerber.zip", "gerber")
        self.failure("INTAKE_CAM")

    def test_pnp_fitted_mid_x(self):
        path = self.native / "pnp.csv"
        data = path.read_bytes().decode("utf-16-le")
        writeback = data.replace('"9mm"', '"10mm"', 1)
        self.assertNotEqual(data, writeback)
        path.write_bytes(writeback.encode("utf-16-le"))
        self.refresh("pnp.csv", "pnp")
        row = self.failure("INTAKE_PNP")["findings"][0]
        self.assertIn("U1 Mid X", row["message"])
        self.assertIn("+1.0000000 mm", row["message"])

    def test_pnp_unpopulated_angle(self):
        path = self.native / "mil.csv"
        path.write_bytes(path.read_bytes().replace('"180"'.encode("utf-16-le"), '"0"'.encode("utf-16-le"), 1))
        self.refresh("mil.csv", "mil")
        self.failure("INTAKE_PNP")

    def test_bom_substitution(self):
        for name, key in (("bom.csv", "bom"), ("default.csv", "default")):
            with self.subTest(name=name):
                path = self.native / name
                old = path.read_bytes()
                path.write_bytes(old.replace("VEML".encode("utf-16-le"), "0EML".encode("utf-16-le"), 1))
                self.refresh(name, key)
                self.failure("INTAKE_BOM")
                path.write_bytes(old)
                self.refresh(name, key)

    def test_protel_net(self):
        path = self.native / "Protel2.net"
        path.write_bytes(path.read_bytes().replace(b"U1-1 ", b"U1-2 ", 1))
        self.refresh("Protel2.net", "Protel2")
        self.failure("INTAKE_PROTEL")

    def test_sheet_net(self):
        path = self.native / "JLCEDA.net"
        sheet = read(path)
        row, = [c for c in sheet["components"].values() if c["props"]["Designator"] == "U1"]
        row["pinInfoMap"]["1"]["net"] = "wrong"
        write(path, sheet)
        self.refresh("JLCEDA.net", "JLCEDA")
        self.failure("INTAKE_NET", "INTAKE_SCH")

    def test_independent_strict_verdicts(self):
        proof = read(self.proof)
        row = {"rule": "synthetic", "detail": ["保留", 3]}
        proof["save"].update(schDrc=[row], schStrict=False)
        proof["reopen"].update(pcbStrict=False, ratlines={"total": 2, "items": [row], "hasMore": True})
        for stage, file in (("save", self.saved), ("reopen", self.rb)):
            data = read(file)
            data.update({k: proof[stage][k] for k in ("schStrict", "schDrc", "pcbStrict", "ratlines")})
            write(file, data)
        write(self.proof, proof)
        self.refresh("evidence/save.json")
        result = self.failure("SCH_STRICT", "PCB_STRICT", "RATLINES")
        self.assertEqual(result["raw_drc"]["save"]["schDrc"], [row])
        self.assertEqual(result["raw_drc"]["reopen"]["ratlines"], proof["reopen"]["ratlines"])
        self.assertEqual(result["summary"]["ratlines"], 2)

    def test_contradictory_raw_save(self):
        row = {"rule": "synthetic", "detail": ["first save"]}
        write(self.saved, {**read(self.saved), "pcbStrict": False, "drc": [row]})
        self.refresh("evidence/save.json")
        report = self.failure("INTAKE_READBACK", "PCB_STRICT")
        self.assertEqual(report["raw_drc"]["save_readback"]["drc"], [row])
        self.assertEqual(report["raw_drc"]["save"]["drc"], [])

    def test_contradictory_raw_reopen(self):
        write(self.rb, {**read(self.rb), "schStrict": False})
        self.refresh()
        report = self.failure("INTAKE_READBACK", "SCH_STRICT")
        self.assertIs(report["raw_drc"]["readback"]["schStrict"], False)
        self.assertIs(report["raw_drc"]["reopen"]["schStrict"], True)

    def test_ambiguous_ratline_count(self):
        rb = read(self.rb)
        rb["ratlines"]["total"] = False
        write(self.rb, rb)
        self.refresh()
        with self.assertRaisesRegex(ValueError, "飞线"):
            load(self.spec)

    def test_stages(self):
        original = self.proof.read_bytes()
        for stage, field, value, code in (
            ("save", "version", "unmatched", "INTAKE_STAGE"),
            ("reopen", "closed", False, "INTAKE_STAGE"),
            ("reopen", "input_project", {"project.eprj3": "0" * 64}, "INTAKE_PROJECT"),
            ("save", "exit", 1, "INTAKE_EXIT"),
        ):
            with self.subTest(stage=stage, field=field):
                proof = json.loads(original)
                proof[stage][field] = value
                write(self.proof, proof)
                self.refresh()
                self.failure(code)

    def test_args(self):
        for stage in ("save", "reopen"):
            with self.subTest(stage=stage):
                name = f"evidence/{stage}-args.json"
                path = self.native / name
                old = path.read_bytes()
                write(path, {**read(path), "action": "wrong"})
                self.refresh(name)
                self.failure("INTAKE_ARGS")
                path.write_bytes(old)
                self.refresh(name)

    def test_shared_args_and_types(self):
        name = "evidence/reopen-args.json"
        path = self.native / name
        original = path.read_bytes()
        for change in ("fitted", "numeric_flag", "missing", "pullups", "extra"):
            with self.subTest(change=change):
                args = json.loads(original)
                if change == "fitted":
                    args["fitted"] = True
                elif change == "numeric_flag":
                    args["fitted"] = 0
                elif change == "missing":
                    del args["hostPullups"]
                elif change == "pullups":
                    args["hostPullups"]["SCL"] *= 2
                else:
                    args["extra"] = None
                write(path, args)
                self.refresh(name)
                self.failure("INTAKE_ARGS")

    def test_recorded_save_failure(self):
        original = self.saved.read_bytes()
        proof = self.proof.read_bytes()
        for field in ("imported", "schSaved"):
            with self.subTest(field=field):
                stages = json.loads(proof)
                stages["save"][field] = False
                write(self.proof, stages)
                write(self.saved, {**json.loads(original), field: False})
                self.refresh("evidence/save.json")
                self.failure("INTAKE_STAGE")

    def test_archived_script(self):
        name = "evidence/reopen.js"
        path = self.native / name
        path.write_bytes(path.read_bytes().replace(b"eda.pcb_Drc.check(true", b"eda.pcb_Drc.check(false"))
        self.refresh(name)
        self.failure("INTAKE_CALL")

    def test_revision_and_unlisted_file(self):
        write(self.spec, {**read(self.spec), "revision": "wrong"})
        (self.native / "extra.txt").write_bytes(b"extra")
        self.failure("INTAKE_ID", "INTAKE_DIGEST")

    def test_invalid_inputs(self):
        original = self.spec.read_bytes()
        for data in (original.replace(b"{", b'{"board":"x",', 1),
                     original.replace(b'"mm"', b'"inch"'),
                     original.replace(b'"native": "native"', b'"native": "../elsewhere"')):
            with self.subTest(data=data[:80]), self.assertRaises(ValueError):
                self.spec.write_bytes(data)
                load(self.spec)
