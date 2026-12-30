"""Trigger A contracts. Only standard library dependencies."""
from collections import Counter
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

import exports
import guard
import planner
from trigger import WINDOWS, fitted
from trigger_cost import all_cases, project_coordinates
from trigger_guard import validate

ROOT = Path(__file__).resolve().parents[1]
EX = ROOT/"examples"


def read(path):
    return json.loads(path.read_bytes())


def project(case):
    return EX/case/"native/project/project.eprj3"


def invoke(*args):
    proc = subprocess.run([sys.executable,"-B","-S","emr.py",*args],cwd=ROOT,capture_output=True)
    if proc.stderr:
        raise AssertionError(proc.stderr)
    return proc.returncode,json.loads(proc.stdout)


class TriggerCost(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sim = all_cases()

    def test_no_invented_prices(self):
        for case in self.sim:
            data = read(EX/"plans"/(case+".json"))
            self.assertEqual(data["bom"],fitted(case))
            self.assertTrue(all(not p["offers"] and not p["stock"] for p in data["parts"].values()))
            result = planner.evaluate(data)
            self.assertEqual(result["费用状态"],"未通过")
            for field in ("单套净用","本批首次支出"):
                self.assertIsNone(result[field]["金额"])
                self.assertIsNone(result[field]["余量"])

    def test_net_and_initial(self):
        self.assertEqual([(c["net_per_assembly"],c["first_payment"]) for c in self.sim.values()],
                         [(632,31046),(632,31046),(618,30874),(618,30874)])

    def test_change_costs(self):
        self.assertEqual(self.sim["AM"]["delta_vs_parent"],dict(net_per_assembly=0,first_payment=0))
        self.assertEqual(self.sim["AD"]["delta_vs_parent"],dict(net_per_assembly=-14,first_payment=-172))

    def test_pack_and_spares(self):
        for data in self.sim.values():
            for row in data["lines"].values():
                minimum = max(row["moq"],row["per_board"]*3+1)
                self.assertLessEqual(minimum,row["order"])
                self.assertLess(row["order"]-minimum,row["step"])
                self.assertEqual(row["order"]%row["step"],0)

    def test_price_tiers(self):
        self.assertEqual(self.sim["AP"]["lines"]["C14663"]["price"],4)
        self.assertEqual(self.sim["AM"]["lines"]["C7836"]["price"],105)
        self.assertEqual(self.sim["AD"]["lines"]["C436349"]["cash"],1460)

    def test_quantity_balance(self):
        for data in self.sim.values():
            self.assertEqual(data["net_per_assembly"]*3+data["leftover_value"],data["components"])
            self.assertEqual(data["boards"],5)
            self.assertEqual(data["assemblies"],3)

    def test_same_reduced_assembly(self):
        self.assertEqual(self.sim["AD"]["lines"],self.sim["AU"]["lines"])
        self.assertEqual((self.sim["AD"]["parts"],self.sim["AP"]["parts"]),(14,16))

    def test_protection_retained(self):
        for data in self.sim.values():
            self.assertEqual(data["lines"]["C436349"]["refs"],["D1","D2","D3","D4","D5"])
            self.assertFalse(data["release"])
            self.assertIsNone(data["budget_remaining"])

    def test_no_reuse_of_old_fixture(self):
        self.assertEqual([d["jig"] for d in self.sim.values()],[12000]*4)

    def test_assembly_gate(self):
        for c,d in self.sim.items():
            for key,p in d["placements"].items():
                expected = ["J1","J2","J3","J4","J5"]
                if c in ("AD","AU"):
                    expected += ["HL1","R5"]
                self.assertEqual(p["excluded"],sorted(expected))
                self.assertEqual(len(p["retained_lines"]),d["parts"])
                self.assertNotEqual(p["sha256"],p["source_sha256"])


class TriggerEvidence(unittest.TestCase):
    def test_check_retains_cost_block(self):
        status,d=invoke("check","examples/plans/AP.json","--project",project("AP"))
        self.assertEqual(status,1)
        self.assertEqual(d["板图对账"]["判定"],"通过")
        self.assertEqual(d["费用状态"],"未通过")

    def test_wrong_parent_same_bom(self):
        code,d=invoke("check","examples/plans/AP.json","--project",project("AM"))
        self.assertEqual(code,1)
        self.assertIn("费用计划版次与所选原生工程版次不符",d["板图对账"]["问题"])

    def test_unmasked_control(self):
        d=exports.reconcile(fitted("AU"),project("AU"))
        self.assertEqual(d["判定"],"不符")
        self.assertEqual(d["对账判定"],"通过")
        self.assertEqual(sorted(r["pad"] for r in d["issues"]),WINDOWS)
        self.assertEqual(d["顶膏"],dict(expected=34,actual=38))

    def test_wrong_sku(self):
        bom=fitted("AP")
        bom["U2"]="wrong"
        d=exports.reconcile(bom,project("AP"))
        self.assertEqual(d["判定"],"不符")
        self.assertEqual(d["差异"][0]["位号"],"U2")

    def test_missing_clamp(self):
        bom=fitted("AD")
        del bom["D4"]
        d=exports.reconcile(bom,project("AD"))
        self.assertEqual(d["判定"],"不符")
        self.assertEqual(d["差异"][0]["位号"],"D4")

    def test_dual_exports(self):
        r=exports.reconcile(fitted("AD"),project("AD"))
        self.assertEqual(set(r["格式"]),{"mil.csv","bom.csv","pnp.csv","default.csv"})
        self.assertEqual([r["格式"][n]["位号数"] for n in ("pnp.csv","mil.csv","bom.csv","default.csv")],
                         [21,21,14,14])
        self.assertEqual(set(r["派装"]),set(fitted("AD")))

    def test_layer_and_hole_counts(self):
        d=exports.reconcile(fitted("AM"),project("AM"))
        self.assertEqual(d["layers"]["holes"]["total"],27)
        self.assertEqual(d["layers"]["copper_order"],[1,15,16,2])
        self.assertEqual(Counter(v["kind"] for v in d["layers"]["records"])["POURED"],2)

    def test_reopen_and_strict(self):
        d=exports.reconcile(fitted("AP"),project("AP"))
        self.assertEqual(set(d["严格检查"]),{"save","reopen"})
        for raw in d["严格检查"].values():
            self.assertTrue(raw["schStrict"] and raw["pcbStrict"])
            self.assertEqual(raw["schDrc"]+raw["drc"],[])
            self.assertEqual(raw["ratlines"],dict(total=0,items=[],hasMore=False))

    def test_missing_export(self):
        with TemporaryDirectory() as name:
            dest=Path(name)/"AP"
            shutil.copytree(EX/"AP",dest)
            (dest/"native/Protel2.net").unlink()
            d=exports.reconcile(fitted("AP"),dest/"native/project/project.eprj3")
            self.assertEqual(d["判定"],"不符")

    def test_rehashed_fake_receipt(self):
        with TemporaryDirectory() as name:
            dest=Path(name)/"AM"
            shutil.copytree(EX/"AM",dest)
            proof=read(dest/"native/proof.json")
            proof["save"]["closed"]=False
            (dest/"native/proof.json").write_text(json.dumps(proof),encoding="utf8")
            d=exports.reconcile(fitted("AM"),dest/"native/project/project.eprj3")
            self.assertEqual(d["判定"],"不符")
            self.assertEqual(d["issues"][0]["code"],"INTAKE_TRIGGER")

    def test_raw_as_machine_rejected(self):
        with TemporaryDirectory() as name:
            dest=Path(name)/"AD"
            shutil.copytree(EX/"AD",dest)
            shutil.copyfile(dest/"native/pnp.csv",dest/"machine.csv")
            d=exports.reconcile(fitted("AD"),dest/"native/project/project.eprj3")
            self.assertEqual(d["判定"],"不符")

    def test_mixed_coordinates_rejected(self):
        with TemporaryDirectory() as name:
            dest=Path(name)/"AP"
            shutil.copytree(EX/"AP",dest)
            shutil.copyfile(EX/"AM/machine-mil.csv",dest/"machine-mil.csv")
            with self.assertRaises(ValueError):
                project_coordinates(dest,"AP",{k:(dest/"native"/k).read_bytes()
                                               for k in ("bom.csv","pnp.csv","mil.csv")})


class TriggerGuard(unittest.TestCase):
    def guarded(self,name):
        return guard.run(EX/"guard"/(name+".json"))

    def test_move(self):
        d=self.guarded("AP-AM")
        self.assertEqual(d["status"],"pass")
        self.assertEqual(d["details"]["moved"],{"D4":[3,0],"J4":[3,0]})
        self.assertEqual(d["details"]["fixture_offset_mm"],0)

    def test_manual_retained(self):
        r=self.guarded("AP-AM")
        self.assertEqual(r["summary"]["manual_count"],2)
        self.assertEqual(r["summary"]["locked_count"],57)
        self.assertEqual(r["details"]["disturbed"],[])

    def test_rollback(self):
        d=self.guarded("AM-AD")
        self.assertTrue(d["rollback"]["verified"])
        self.assertFalse(d["rollback"]["wrote_files"])
        self.assertEqual(d["rollback"]["baseline_sha256"],d["rollback"]["snapshot_sha256"])

    def test_only_indicator_removed(self):
        d=self.guarded("AM-AD")
        self.assertEqual(d["status"],"pass")
        self.assertEqual(d["details"]["removed"],["HL1","R5"])
        self.assertFalse(d["details"]["changed_objects"])

    def test_unmasked_rejected(self):
        r=self.guarded("AM-AU")
        self.assertEqual(r["status"],"fail")
        self.assertEqual(r["issues"][0]["code"],"TRIGGER_ASSEMBLY")

    def test_old_fixture_rejected(self):
        r=self.guarded("AP-fixture")
        self.assertEqual(r["issues"][0]["code"],"FIXTURE_MISALIGN")
        self.assertEqual(r["issues"][0]["offset_mm"],3)

    def test_locked_request_rejected(self):
        code,r=invoke("guard","examples/guard/AP-conflict.json")
        self.assertEqual(code,1)
        self.assertEqual(r["issues"][0]["refs"],["J1"])

    def test_original_drift_rejected(self):
        d=self.guarded("AP-drift")
        self.assertFalse(d["summary"]["original_matches"])
        self.assertEqual(d["issues"][0]["code"],"ORIGINAL_DRIFT")
        self.assertTrue(d["rollback"]["verified"])

    def test_guard_invalid_parent(self):
        req=read(EX/"guard/AP-AM.json")["request"]
        req["target"]="AD"
        with self.assertRaises(ValueError):
            validate(req)

    def test_guard_boolean_coordinate_rejected(self):
        req=read(EX/"guard/AP-AM.json")["request"]
        req["fixture_j4_mm"]=[True,2]
        with self.assertRaises(ValueError):
            validate(req)

