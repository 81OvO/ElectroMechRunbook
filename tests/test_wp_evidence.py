"""Exercise authentic revision guards and pure in-memory negative comparisons."""
from collections import Counter
import json
from pathlib import Path
import unittest

import guard
from exports import _compare_bom, _Mismatch, _parse_table, _report
from wp_contract import AUX, bom, pads
from wp_evidence import _centre, _compare_nets, _stencil
from wp_guard import (_assembly_records, _component_map, _parent_chain, _version,
                      HAND, validate_request)

EX = Path(__file__).resolve().parents[1] / "examples"
SEVEN = {"C7.1", "C7.2", "R8.1", "R8.2", "Q2.E1", "Q2.E2", "Q2.C"}


def native(case, path):
    return (EX / case / "native" / path).read_bytes()


def manifest(name):
    return EX / "guard" / (name + ".json")


class GuardedRevisions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.results = {name: guard.run(manifest(name)) for name in
                       ("WP-WPT", "WPT-WM", "WM-WD", "WM-WU", "WPT-conflict", "WPT-drift")}

    def test_complete_object_scope_and_rollback(self):
        expected = {
            "WP-WPT": dict(retained=166, modified=16, removed=6),
            "WPT-WM": dict(retained=161, replaced=16, modified=5, added=28),
            "WM-WD": dict(retained=210)}
        for name, stats in expected.items():
            with self.subTest(name=name):
                result = self.results[name]
                self.assertEqual((result["status"], result["issues"]), ("pass", []))
                s = result["summary"]
                self.assertEqual(s["objects"], stats)
                self.assertEqual(len(result["details"]["retired"]), stats.get("replaced", stats.get("removed", 0)))
                self.assertEqual((s["locked_count"], s["native_lock_records"]), (16, 28))
                self.assertEqual(s["retained_locks"], 7 if name == "WP-WPT" else 16)
                self.assertIs(s["version_advanced"], name != "WM-WD")
                self.assertIs(result["release"], False)
        for result in self.results.values():
            rb = result["rollback"]
            self.assertEqual((rb["verified"], rb["wrote_files"]), (True, False))
            self.assertEqual(rb["baseline_sha256"], rb["snapshot_sha256"])

    def test_original_locked_segment_and_retirement_by_kind(self):
        for name in ("WP-WPT", "WPT-WM", "WM-WD"):
            details = self.results[name]["details"]
            a, b = details["hand"]
            self.assertEqual((a["key"], b["key"]), (HAND, HAND))
            self.assertEqual((a["id"], b["id"]), ("6fb66caf58d8c2c3",)*2)
            self.assertIs(b["actual_mil"]["locked"], True)
            if name == "WP-WPT":
                self.assertIs(a["actual_mil"]["locked"], False)
                self.assertEqual(a["expected_mm"]["end"], [35.3, 7.1])
                self.assertEqual(b["expected_mm"]["end"], [35.3, 6.0])
            else:
                self.assertEqual(a, b)
        keys = self.results["WPT-WM"]["details"]["retired"]
        types = Counter(k.split("/")[0] if "/" in k else "LINE" for k in keys)
        self.assertEqual(types, {"LINE": 13, "FILL": 2, "VIA": 1})

    def test_conflict_and_locked_text_drift(self):
        coll = self.results["WPT-conflict"]
        self.assertEqual({q["code"] for q in coll["issues"]}, {"LOCK_CONFLICT", "MOVE_CHANGED"})
        gap = coll["details"]["clearance"]
        self.assertEqual((gap["locked"], gap["j2_mm"], gap["overlap_mm2"], gap["shortfall_mm"]),
                         ("S1", [43, 11], 10.88, .5))
        drift = self.results["WPT-drift"]
        issues = {q["code"]:q for q in drift["issues"]}
        self.assertEqual(set(issues), {"ORIGINAL_DRIFT", "ORIGINAL_TEXT"})
        text = issues["ORIGINAL_TEXT"]
        self.assertEqual((text["id"], text["expected"], text["actual"], text["originally_locked"]),
                         ("f19b18aeee3e707c", "SET", "SET!", True))
        self.assertIs(drift["summary"]["original_matches"], False)

    def test_real_wu_is_detected_despite_the_matching_assembly_table(self):
        for name, count in (("WM-WD",13), ("WM-WU",6)):
            result = self.results[name]
            self.assertIs(result["summary"]["version_advanced"], False)
            self.assertIn("没有前进", result["summary"]["warning"])
            delta = result["details"]["assembly_delta"]
            self.assertEqual(set(delta), {"PCB", "SCH_PAGE"})
            for rows in delta.values():
                self.assertEqual(len(rows), count)
                self.assertEqual({r["pad"] for r in rows if "pad" in r}, SEVEN if count==13 else set())
                self.assertEqual({(r["ref"],r["key"]) for r in rows if "ref" in r},
                                 {(ref,k) for ref in AUX for k in ("Add into BOM","EMR_Fitted")})
        for filename in ("bom.csv", "default.csv", "mil.csv", "pnp.csv"):
            self.assertEqual(native("WU",filename), native("WD",filename))
        wu = self.results["WM-WU"]
        self.assertEqual(wu["status"], "fail")
        self.assertEqual([q["code"] for q in wu["issues"]], ["WP_PASTE"]*7)
        self.assertEqual({q["pad"] for q in wu["issues"]}, SEVEN)

    def test_wrong_parent_and_absent_hand_segment(self):
        r = json.loads(manifest("WM-WD").read_bytes())["request"]
        for request in (dict(r,parent="WPT"), dict(r,manual_lines=[]), dict(r,manual_lines=["", "other"])):
            with self.assertRaises(ValueError):
                validate_request(request)
        t, m, d = (json.loads(native(case, "proof.json")) for case in ("WPT","WM","WD"))
        _parent_chain(m, d, m["reopen"]["project"])
        for parent, actual in ((t,t), (m,t), (m,d)):
            with self.assertRaisesRegex(ValueError, "父版"):
                _parent_chain(parent, d, actual["reopen"]["project"])

    def test_same_version_is_rejected_for_motion_and_the_legacy_protocol(self):
        for case in ("WM", "WPT"):
            for number in ("41", "42"):
                with self.assertRaises(ValueError):
                    _version("42", number, case)
        for case in ("WD", "WU"):
            with self.assertRaises(ValueError):
                _version("42", "43", case)
        # Run the legacy identity gate itself on the exact same snapshot twice.
        files = guard._tree(EX / "WM/native/project")
        old = guard._native(files, wp="WM")
        codes = []
        guard._identity(old, old, {"baseline":files, "candidate":files},
                        lambda code, *args, **kwargs: codes.append(code))
        self.assertEqual(codes, ["BOARD_VERSION"])


class AssemblyRecords(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.read = json.loads(native("WM", "readback.json"))
        cls.fp = {c["fp"]:c["ref"] for c in cls.read["after"] if c["ref"] in AUX}

    def test_mixed_or_unchanged_assembly_is_refused_in_both_documents(self):
        for kind, path in (("PCB","project/pcb/Worklight.epcb2"), ("SCH_PAGE","project/sch/WorklightA/Control.esch2")):
            refs = _component_map({"read": self.read}, kind)
            m,d,u = [native(case,path) for case in ("WM","WD","WU")]
            self.assertEqual(len(_assembly_records(m,d,refs,self.fp,"WD")),13)
            for wrong, claimed in ((m,"WD"), (m,"WU"), (u,"WD"), (d,"WU")):
                with self.subTest(kind=kind, claimed=claimed), self.assertRaises(ValueError):
                    _assembly_records(m,wrong,refs,self.fp,claimed)

    def test_extra_field_header_change_or_unrelated_edit_is_refused(self):
        path = "project/pcb/Worklight.epcb2"
        m,d = native("WM",path), native("WD",path)
        refs = _component_map({"read": self.read}, "PCB")
        token = b'"topPasteExpansion":-23'
        for old,new in ((token,token+b',"extra":true'),(token,b'"topPasteExpansion":-22'),
                        (token,b'"topPasteExpansion": -23'),(b'"ticket":2106,',b'"ticket":2105,'),
                        (b'"text":"SET"',b'"text":"SET!"')):
            # Only a pure comparator sees these byte strings. No project or receipt is rewritten.
            with self.subTest(change=new):
                self.assertIn(old,d)
                with self.assertRaises(ValueError):
                    _assembly_records(m,d.replace(old,new,1),refs,self.fp,"WD")


class FaultComparisons(unittest.TestCase):
    def test_swapped_or_missing_pin_and_connected_nc(self):
        truth = {key:p["net"] for key,p in pads("WM").items()}
        wrong = {k:v for k,v in truth.items() if k!="Q1.E2"}
        wrong["J1.A5"],wrong["J1.B5"] = wrong["J1.B5"],wrong["J1.A5"]
        wrong["U2.3"] = "V5F"
        found = []
        _compare_nets("合成反例", truth, wrong, lambda code,msg,**info: found.append(info["pad"]))
        self.assertEqual(set(found), {"J1.A5","J1.B5","U2.3","Q1.E2"})

    def test_seventy_five_wrong_windows(self):
        truth = pads("WD")
        wrong = Counter(_centre(row) for row in truth.values() if row["paste"])
        wrong[_centre(truth["F1.1"])] -= 1
        wrong[_centre(truth["Q2.E2"])] += 1
        self.assertEqual(wrong.total(),75)
        found = {}
        _stencil(truth, wrong, lambda code,msg,**q: found.update({q["pad"]:(q["expected"],q["actual"])}))
        self.assertEqual(found, {"F1.1":(1,0), "Q2.E2":(0,1)})

    def test_fitted_bom_rejects_extra_dnp_and_part_swap(self):
        def rows(case):
            return _parse_table("bom.csv", native(case,"bom.csv"), _report(), wp=True)
        selected = rows("WD")
        selected["U1"],selected["U2"] = selected["U2"],selected["U1"]
        for table, expected in ((rows("WM"),set(AUX)),(selected,{"U1","U2"})):
            report = _report()
            with self.assertRaises(_Mismatch):
                _compare_bom(bom("WD"), table, report)
            self.assertEqual({r["位号"] for r in report["差异"]},expected)


if __name__ == "__main__":
    unittest.main()
