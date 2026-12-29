"""Read packaged exports and mutate disposable copies. No EDA calls."""

import csv
import hashlib
import io
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest

from exports import check_bom, reconcile

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
TABLES = EXAMPLES / "tables"
INDEX = "project/project.eprj3"


def load(path):
    return json.loads(path.read_bytes())


def encode(obj):
    return json.dumps(obj, ensure_ascii=False).encode("utf-8")


def text_bytes(text):
    return b"\xff\xfe" + text.encode("utf-16-le")


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def plan(case):
    return load(EXAMPLES / "plans" / (case + ".json"))["bom"]


class Tables(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bom = load(TABLES / "expected.json")
        cls.good = (TABLES / "good.csv").read_bytes()

    def test_literal_fields(self):
        result = check_bom(self.bom, self.good)
        self.assertEqual(result["判定"], "通过")
        self.assertEqual(result["格式"]["bom.csv"]["文件头"], "FF FE")
        self.assertEqual(result["格式"]["bom.csv"]["分隔"], "TAB")
        row = result["逐行"][0]
        self.assertEqual((row["Designator"], row["Manufacturer Part"], row["Name"], row["Supplier Part"]),
                         ("R001A", "000471", "上拉,通道甲", "00000031"))
        self.assertEqual(result["实装"], self.bom)

    def test_bad_demonstrations(self):
        for case, reason in (("comma", "制表符"), ("lost-zero", "料号"), ("suffix", "R001B")):
            with self.subTest(case=case):
                result = check_bom(self.bom, (TABLES / (case + ".csv")).read_bytes())
                self.assertEqual(result["判定"], "不符")
                self.assertIn(reason, " ".join(result["问题"]))

    def test_fail_before_conversion(self):
        text = self.good[2:].decode("utf-16-le")
        for raw in (self.good[2:], self.good[:-1], text.encode("utf-8"),
                    b"\xfe\xff" + text.encode("utf-16-be"), b"\xff\xfe" + self.good,
                    b"\xff\xfe\x00\xd8", text_bytes(text.replace("R001B", "R001A")),
                    text_bytes(text.replace("Manufacturer Part", "Supplier Part")),
                    text_bytes(text.replace("Quantity\tDesignator", "Designator\tQuantity")),
                    text_bytes(text.replace("R001A", " R001A")),
                    text_bytes(text.replace("上拉,通道甲", "上拉\t通道甲")),
                    text_bytes(text.replace("000471", '"000471')),
                    text_bytes(text.replace("\tyes\t", "\tno\t")), text_bytes(text + "\n")):
            with self.subTest(digest=sha(raw)):
                result = check_bom(self.bom, raw)
                self.assertEqual(result["判定"], "不符")
                self.assertNotIn("逐行", result)
                self.assertFalse(result["实装"])

    def test_identifiers_must_be_text(self):
        for data in ({}, {"R001A": 471}, {"R001A": False}, {"R001A": " 000471"}):
            with self.subTest(data=data), self.assertRaises(ValueError):
                check_bom(data, self.good)


class Project(unittest.TestCase):
    def test_fitted_subsets_and_interface(self):
        reports = {}
        for case, excluded in (("A", ["J1"]), ("M", ["J1"]), ("B", ["J1", "R1", "R2"])):
            root = EXAMPLES / case / "native"
            result = reports[case] = reconcile(plan(case), root / INDEX)
            self.assertEqual(result["判定"], "通过", result["问题"])
            self.assertEqual(result["版次"], case)
            self.assertEqual(result["实装"], plan(case))
            self.assertEqual(set(result["派装"]), set(plan(case)))
            self.assertIn("未通过时无效，不可直接交给机台", result["派装说明"])
            self.assertEqual(result["排除"], excluded)
            self.assertEqual(result["板上件数"], 5)
            self.assertEqual(result["实装件数"], 5 - len(excluded))
            self.assertEqual(result["证据SHA256"], sha((root / "proof.json").read_bytes()))
            self.assertEqual(result["格式"]["default.csv"]["位号数"], len(plan(case)))
            self.assertEqual(result["坐标"]["R1"]["Rotation"], "180")
            self.assertIn("reopen", result["严格检查"])
        self.assertEqual(reports["A"]["实装"], reports["M"]["实装"])
        self.assertNotEqual(reports["A"]["版次"], reports["M"]["版次"])
        self.assertEqual(reports["A"]["坐标"]["J1"]["Mid X"], "7.73mm")
        self.assertEqual(reports["M"]["坐标"]["J1"]["Mid X"], "10.27mm")
        self.assertEqual(reports["M"]["坐标"], reports["B"]["坐标"])
        self.assertNotEqual(reports["M"]["派装"], reports["B"]["派装"])

    def test_four_layers_noncentric_locations(self):
        root = EXAMPLES / "M4/native"
        bom = {p["ref"]: p["mpn"] for p in load(root / "plan.json")["parts"] if p["fit"]}
        report = reconcile(bom, root / INDEX)
        self.assertEqual(report["判定"], "通过", report["问题"])
        self.assertEqual((report["实装件数"], report["板上件数"]), (14, 21))
        self.assertNotEqual(report["派装"]["U2"]["Mid Y"], report["派装"]["U2"]["Ref Y"])
        self.assertEqual(report["派装"]["U1"]["Pins"], "196")

    def test_plan_differences(self):
        result = reconcile({**plan("A"), "U1": "MODIFIED", "J1": "EXTRA"},
                           EXAMPLES / "B/native" / INDEX)
        self.assertEqual(result["判定"], "不符")
        self.assertEqual({item["位号"] for item in result["差异"]}, {"J1", "R1", "R2", "U1"})
        self.assertNotIn("派装", result)

    def test_wrong_entry(self):
        with self.assertRaises(ValueError):
            reconcile(plan("M"), EXAMPLES / "M/native/bom.csv")


class Changes(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = shutil.copytree(EXAMPLES / "M/native", Path(temp.name) / "native")
        self.proof = load(self.root / "proof.json")
        self.read = load(self.root / "readback.json")

    def replace(self, name, raw):
        """Update the local evidence so the next check must exercise the file's semantics."""
        (self.root / name).write_bytes(raw)
        self.proof["files"][name] = sha(raw)
        if name.startswith("project/"):
            short = name.removeprefix("project/")
            for phase in ("save", "reopen"):
                self.proof[phase]["project"][short] = sha(raw)
            self.proof["reopen"]["input_project"][short] = sha(raw)
        if name.endswith(".csv"):
            info = next(f for f in self.read["files"] if f["key"] == Path(name).stem)
            info.update(sha256=sha(raw), size=len(raw), prefix=raw[:8].hex())
            self.replace("readback.json", encode(self.read))
        (self.root / "proof.json").write_bytes(encode(self.proof))

    def update_table(self, name, ref, column, value):
        text = (self.root / name).read_bytes()[2:].decode("utf-16-le")
        rows = list(csv.reader(io.StringIO(text), delimiter="\t"))
        match = next(row for row in rows[1:] if row[rows[0].index("Designator")] == ref)
        match[rows[0].index(column)] = value
        out = io.StringIO(newline="")
        csv.writer(out, delimiter="\t").writerows(rows)
        self.replace(name, text_bytes(out.getvalue()))

    def reject(self, reason):
        report = reconcile(plan("M"), self.root / INDEX)
        self.assertEqual(report["判定"], "不符")
        self.assertIn(reason, " ".join(report["问题"]))
        self.assertNotIn("派装", report)

    def test_unlisted_file(self):
        (self.root / "extra.txt").write_text("unlisted", encoding="utf-8")
        self.reject("清单")

    def test_missing_schematic(self):
        next((self.root / "project").rglob("*.esch2")).unlink()
        self.reject("缺件")

    def test_stale_archive(self):
        shutil.copyfile(EXAMPLES / "A/native/gerber.zip", self.root / "gerber.zip")
        self.reject("gerber.zip")

    def test_swapped_project_index(self):
        index = load(self.root / INDEX)
        next(iter(index["profile"]["pcbs"].values()))["board"] = "different"
        self.replace(INDEX, encode(index))
        self.reject("从属")

    def test_project_member_changed(self):
        path = next((self.root / "project/pcb").glob("*.epcb2"))
        before = path.read_bytes()
        old = plan("M")["U1"].encode()
        self.assertIn(old, before)
        self.replace(path.relative_to(self.root).as_posix(), before.replace(old, b"OTHER"))
        self.reject("属性")

    def test_missing_column(self):
        table = (self.root / "pnp.csv").read_bytes()
        self.replace("pnp.csv", table.replace("Mid X".encode("utf-16-le"), "X".encode("utf-16-le")))
        self.reject("列名")

    def test_duplicate_key(self):
        self.replace("readback.json", b'{"ready": true, ' + encode(self.read)[1:])
        self.reject("重复")

    def test_closed_state(self):
        self.proof["save"]["closed"] = False
        (self.root / "proof.json").write_bytes(encode(self.proof))
        self.reject("关闭")

    def test_empty_first_input(self):
        self.proof["save"]["input_project"] = {}
        (self.root / "proof.json").write_bytes(encode(self.proof))
        self.reject("输入工程")

    def test_saved_part_drift(self):
        record = load(self.root / "evidence/save.json")
        record["after"][0]["mpn"] = "CHANGED"
        self.replace("evidence/save.json", encode(record))
        self.reject("首存与重开实装")

    def test_saved_position_drift(self):
        record = load(self.root / "evidence/save.json")
        record["after"][0]["position"][1] += 1
        self.replace("evidence/save.json", encode(record))
        self.reject("首存与重开位姿")

    def test_reopen_id(self):
        self.read["current"]["uuid"] = "different"
        self.replace("readback.json", encode(self.read))
        self.reject("活动文档")

    def test_arguments_from_another_revision(self):
        name = "evidence/reopen-args.json"
        self.replace(name, (EXAMPLES / "A/native" / name).read_bytes())
        self.reject("版次")

    def test_wrong_fitted_option(self):
        name = "evidence/reopen-args.json"
        options = load(self.root / name)
        options["fitted"] = False
        self.replace(name, encode(options))
        self.reject("实装选择")

    def test_wrong_host_option(self):
        name = "evidence/save-args.json"
        options = load(self.root / name)
        options["hostPullups"] = {"BUS": 4700}
        self.replace(name, encode(options))
        self.reject("上拉约定")

    def test_matching_but_wrong_host_values(self):
        self.root = shutil.copytree(EXAMPLES / "B/native", self.root.parent / "unpopulated")
        self.proof = load(self.root / "proof.json")
        for host in ({"SCL": 4700, "SDA": 47}, {"SCL": 4700}, {"SCL": 4700, "OTHER": 4700}):
            with self.subTest(host=host):
                for name in ("evidence/save-args.json", "evidence/reopen-args.json"):
                    options = load(self.root / name)
                    options["hostPullups"] = host
                    self.replace(name, encode(options))
                result = reconcile(plan("B"), self.root / INDEX)
                self.assertEqual(result["判定"], "不符")
                self.assertIn("上拉约定", " ".join(result["问题"]))

    def test_changed_common_argument(self):
        name = "evidence/reopen-args.json"
        options = load(self.root / name)
        options["title"] = "modified"
        self.replace(name, encode(options))
        self.reject("操作参数")

    def test_strict_failure_preserved(self):
        failures = [{"message": "test"}]
        for item in (self.proof["reopen"], self.read):
            item.update(pcbStrict=False, drc=failures)
        self.replace("readback.json", encode(self.read))
        result = reconcile(plan("M"), self.root / INDEX)
        self.assertEqual(result["判定"], "不符")
        self.assertEqual(result["严格检查"]["reopen"]["drc"], failures)

    def test_unchanged_mid_but_wrong_first_pad(self):
        self.update_table("pnp.csv", "C1", "Pad X", "8.20mm")
        self.update_table("mil.csv", "C1", "Pad X", "322.8mil")
        self.reject("Pad X")

    def test_swapped_locations(self):
        self.update_table("pnp.csv", "R1", "Mid X", "12.6mm")
        self.update_table("pnp.csv", "R2", "Mid X", "5.4mm")
        self.reject("Mid X")

    def test_invalid_mil(self):
        self.update_table("mil.csv", "J1", "Ref Y", "126mm")
        self.reject("单位")

    def test_nonfinite_mm(self):
        self.update_table("pnp.csv", "U1", "Mid X", "NaNmm")
        self.reject("数值")

    def test_rotation(self):
        self.update_table("pnp.csv", "R1", "Rotation", "0")
        self.reject("Rotation")

    def test_layer(self):
        self.update_table("mil.csv", "R2", "Layer", "B")
        self.reject("Layer")

    def test_wrong_count(self):
        self.update_table("default.csv", "R1,R2", "Quantity", "1")
        self.reject("数量")

    def test_dnp_in_bom(self):
        self.read["after"][0]["bom"] = False
        self.replace("readback.json", encode(self.read))
        self.reject("实装")

    def test_supplier_part_changed(self):
        self.update_table("bom.csv", "C1", "Supplier Part", "0000001")
        self.reject("Supplier Part")
