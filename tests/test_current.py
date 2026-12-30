"""Synthetic measurements use real in-memory Gerber/drill geometry, never CLI attestations."""
from contextlib import redirect_stdout
from copy import deepcopy
from decimal import Decimal
from fractions import Fraction
from hashlib import sha256
from importlib.util import find_spec
from io import StringIO
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import current

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
M4 = json.loads((EXAMPLES / "current-m4.json").read_bytes(), parse_float=Decimal)
GEOMETRY = find_spec("shapely") and find_spec("numpy")


def _synthetic(*resistances, path="return", broken=False):
    """In-memory routing variants. They carry only explicit synthetic provenance."""
    from emrgeo.metal.engine import run
    from examples.current.generate import artwork

    n = len(resistances)
    board = current._coupon(n)
    loop = board["loops"][0]
    if path == "supply":
        loop["power"], loop["ground"] = loop["ground"], loop["power"]
    raw = artwork(n, broken=broken)
    archive = sha256(raw).hexdigest()
    proof = sha256(json.dumps([board, archive], sort_keys=True).encode()).hexdigest()
    identity = dict(board=board["id"], revision="test", proof_sha256=proof)
    ctx = dict(spec=dict(identity, units="mm", schema="current-fixture-v1"), board=board,
               archive=Path("fixture.zip"), archive_sha256=archive)
    with patch.object(Path, "read_bytes", return_value=raw):
        metal = run(ctx)
    if not broken and metal["status"] != "pass":
        raise AssertionError(metal["findings"])
    fixture = dict(status="pass", synthetic=True, native_verified=False,
                   proof_sha256=proof, archive_sha256=archive)
    result = dict(identity, synthetic=True, native_verified=False, stages=dict(fixture=fixture, metal=metal))
    data = json.loads((EXAMPLES / "current" / ("two-open.json" if n == 2 else "pass.json")).read_bytes())
    data.update(identity, archive_sha256=archive, via_uohm={f"v{i}": v for i,v in enumerate(resistances)})
    if path == "supply":
        data["bundle"]["path"] = path
        data["supply"], data["return"] = data["return"], data["supply"]
    return data, ctx, result


def _codes(report):
    return [item["code"] for item in report["issues"]]


def _edit(data, path, value):
    node = data
    *parents, key = path.split(".")
    for k in parents:
        node = node[int(k) if k.isdigit() else k]
    node[key] = value


class InputTests(unittest.TestCase):
    def test_invalid_data_value_or_unit(self):
        for key, values in {
            "schema": ["current-v2", 1, False],
            "units": ["mm", {"length": "mm"}], "units.current": ["A"],
            "units.resistance": ["mohm"], "units.voltage": ["mV"],
            "drop_one": [0, 1, "yes"], "proof_sha256": ["xyz"],
            "budget_uV": [0, -1, True, "20000", float("nan")],
            "load_mA": [False, 0, [], 10**1000, float("inf"), Decimal("1e999999999"),
                        Decimal("1e-999999999"), Decimal("1.123456789012345678901234567890123456")],
            "temperature_degC": [False, -273.15, "40"],
            "limit_each_mA": [0, -1, False], "common_uohm.contacts": [0, -1],
            "via_uohm.v6": [0, -1, "1000", True], "via_uohm.v100": [5],
            "bundle.vias.0.span": [[1,1], [4,1], [1,True], [1], [1,2,3]],
            "bundle.vias.0.xy_mm": [[True,0], [1], [1,Decimal("1e999")]],
            "bundle.bus_layers": [[2,2], [True]], "bundle.common_via": ["v6"],
            "bundle.path": ["ground"], "bundle.assume_equipotential": [1],
            "return.pads": [["A","A"]], "load_A": [1],
        }.items():
            for value in values:
                with self.subTest(field=key, value=value):
                    data = deepcopy(M4)
                    _edit(data, key, value)
                    with self.assertRaises(ValueError):
                        current.evaluate(data, {}, {})

    def test_duplicate_ids_and_size_limit(self):
        for count in (2, 65):
            data = deepcopy(M4)
            rows = data["bundle"]["vias"]
            rows.extend(dict(rows[0], id="v6" if count == 2 else f"test{i}") for i in range(count-1))
            with self.assertRaises(ValueError):
                current.evaluate(data, {}, {})

    def test_missing_does_not_mask_a_type_error(self):
        data = deepcopy(M4)
        del data["return"]
        data["via_uohm"]["v6"] = False
        with self.assertRaises(ValueError):
            current.evaluate(data, {}, {})

    def test_missing_or_null_evidence_is_never_zero(self):
        for path in ("return", "return.pads", "supply.net", "bundle.vias", "bundle.at",
                     "bundle.vias.0.span", "bundle.vias.0.id", "bundle.vias.0.xy_mm",
                     "common_uohm", "common_uohm.return", "common_uohm.contacts",
                     "load_mA", "via_uohm", "via_uohm.v6", "limit_each_mA", "drop_one",
                     "budget_uV", "limit_source", "resistance_source", "temperature_degC",
                     "revision", "archive_sha256", "proof_sha256"):
            with self.subTest(field=path):
                data = deepcopy(M4)
                _edit(data, path, None)
                report = current.evaluate(data, {}, dict(revision="M4", board="M4", proof_sha256="a"*64))
                self.assertEqual(report["status"], "unknown")
                self.assertIn("UNKNOWN", _codes(report))
                self.assertFalse(report["cases"])
                self.assertFalse(report["release"])


@unittest.skipUnless(GEOMETRY, "需要实铜依赖")
class BundleTests(unittest.TestCase):
    def evaluate(self, *args):
        data, ctx, result = args
        before = deepcopy(args)
        out = current.evaluate(data, ctx, result)
        self.assertEqual(args, before)
        json.dumps(out, allow_nan=False)
        self.assertFalse(out["release"])
        self.assertIn("温升", out["scope"])
        for case in out["cases"]:
            if not case["survivors"]:
                self.assertIsNone(case["drop_uV"])
                self.assertIsNone(case["conservation"])
                continue
            self.assertTrue(case["conservation"]["exact"])
            self.assertEqual(case["conservation"]["error_mA"], 0)
            self.assertEqual(sum(Fraction(v["current_mA_exact"]) for v in case["branches"]),
                             Fraction(data["load_mA"]))
            self.assertEqual(case["survivors"], [v["id"] for v in case["branches"]])
        return out

    def test_three_equal_each_fault_and_exact_kcl(self):
        for path in ("supply", "return"):
            out = self.evaluate(*_synthetic(2000, 2000, 2000, path=path))
            self.assertEqual(out["status"], "pass", out)
            self.assertEqual(out["summary"]["passed"], 4)
            normal, *faults = out["cases"]
            self.assertEqual(normal["drop_uV_exact"], "40000/3")
            self.assertEqual([v["current_mA_exact"] for v in normal["branches"]], ["2000/3"]*3)
            self.assertEqual([f["failed"] for f in faults], ["v0","v1","v2"])
            for case in faults:
                self.assertEqual(case["drop_uV"], 14000)
                self.assertNotIn(case["failed"], case["survivors"])
                self.assertEqual([v["current_mA"] for v in case["branches"]], [1000,1000])

    def test_two_equal_voltage_ok_both_survivors_over(self):
        out = self.evaluate(*_synthetic(2000, 2000))
        self.assertEqual(out["status"], "fail", out)
        self.assertEqual([r["drop_uV"] for r in out["cases"]], [14000,16000,16000])
        self.assertTrue(all(r["drop_ok"] for r in out["cases"]))
        self.assertEqual(_codes(out), ["VIA_OVER", "VIA_OVER"])
        self.assertEqual([(r["failed"],r["via"],r["over_mA"]) for r in out["issues"]],
                         [("v0","v1",600), ("v1","v0",600)])

    def test_unequal_conductance_not_average(self):
        out = self.evaluate(*_synthetic(1000, 4000))
        normal, fault1, fault2 = out["cases"]
        self.assertEqual([r["drop_uV"] for r in out["cases"]], [13600, 20000, 14000])
        self.assertTrue(fault1["drop_ok"])
        self.assertEqual([r["current_mA"] for r in normal["branches"]], [1600,400])
        self.assertEqual([r["over_mA"] for r in normal["branches"]], [200,0])
        self.assertEqual(_codes(out), ["VIA_OVER"]*3)
        self.assertEqual(fault2["branches"][0]["current_mA"], 2000)

    def test_thresholds_before_rounding(self):
        data, ctx, result = _synthetic(2000, 2000)
        data.update(limit_each_mA=1000, budget_uV=14000, drop_one=False)
        self.assertEqual(self.evaluate(data, ctx, result)["status"], "pass")
        data["load_mA"] = Decimal("2000.0000000000000001")
        out = self.evaluate(data, ctx, result)
        self.assertEqual(_codes(out), ["DROP_OVER", "VIA_OVER", "VIA_OVER"])
        self.assertEqual(out["assumptions"]["exact"]["load_mA"], "2000.0000000000000001")
        self.assertEqual(Fraction(out["issues"][1]["over_mA_exact"]), Fraction(1, 2*10**16))
        self.assertEqual(Fraction(out["issues"][0]["over_uV_exact"]), Fraction(7, 10**16))

    def test_extreme_resistance_ratio_and_voltage_only(self):
        data, ctx, result = _synthetic(Decimal("1e-24"), Decimal("1e24"))
        data.update(limit_each_mA=2000, budget_uV=12000)
        out = self.evaluate(data, ctx, result)
        self.assertEqual(_codes(out), ["DROP_OVER"]*3)
        self.assertGreater(out["cases"][0]["branches"][1]["current_mA"], 0)
        self.assertGreater(out["cases"][0]["drop_over_uV"], 0)

    def test_broken_copper_open(self):
        data, ctx, result = _synthetic(2000, 2000, broken=True)
        self.assertIn("VIA_RAIL", ctx["cam"]["opens"])
        out = self.evaluate(data, ctx, result)
        self.assertEqual(_codes(out), ["OPEN"])
        self.assertFalse(out["cases"])

    def test_omitted_parallel_via_blocks_calculation(self):
        data, ctx, result = _synthetic(2000, 2000, 2000)
        data["bundle"]["vias"].pop()
        del data["via_uohm"]["v2"]
        out = self.evaluate(data, ctx, result)
        self.assertEqual(_codes(out), ["OUT_OF_SCOPE"])
        self.assertFalse(out["cases"])

    def test_metal_and_intake_evidence_required(self):
        base = _synthetic(2000, 2000)
        for target, key, value in [
            (1,"cam",None), (1,"cam.post_drill",False), (1,"cam.plates_inferred_from_board",True),
            (1,"cam.archive_sha256","0"*64), (1,"cam.physical_shorts",[{}]), (1,"cam.fills",[]),
            (1,"cam.drills.0.layers",[1]), (1,"cam.drills.0.plated",False),
            (1,"cam.drills.0.xy",[2,0]), (1,"board.vias.0.net","PLAIN"),
            (2,"stages.fixture.status","fail"), (2,"stages.metal.status","unknown"),
            (2,"stages.metal.terminals",{}),
        ]:
            with self.subTest(key=key):
                args = deepcopy(base)
                _edit(args[target], key, value)
                out = self.evaluate(*args)
                self.assertNotEqual(out["status"], "pass")
                self.assertFalse(out["cases"])
        base[2]["stages"]["metal"]["terminals"]["J.4"]["complete"] = False
        self.assertEqual(_codes(self.evaluate(*base)), ["OPEN"])


@unittest.skipUnless(GEOMETRY, "需要实铜依赖")
class NativeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from emrgeo.review import _run
        cls.result, cls.ctx = _run(EXAMPLES / "M4" / "inspect.json", True)

    def test_real_snapshot_and_single_open(self):
        data = deepcopy(M4)
        out = current.evaluate(data, self.ctx, self.result)
        self.assertEqual(out["status"], "pass", out)
        self.assertEqual(out["evidence"]["common_via"]["id"], "v7")
        self.assertEqual(out["evidence"]["vias"][0]["xy_mm"], [24.7,20.9])
        self.assertEqual(out["cases"][0]["drop_uV"], 8000)
        data["drop_one"] = True
        self.assertEqual(data, json.loads((EXAMPLES / "current-m4-open.json").read_bytes(),
                                         parse_float=Decimal))
        out = current.evaluate(data, self.ctx, self.result)
        self.assertEqual(_codes(out), ["OPEN"])
        self.assertEqual(out["cases"][1]["failed"], "v6")
        self.assertEqual(out["cases"][1]["survivors"], [])
        self.assertIsNone(out["cases"][1]["drop_uV"])

    def test_wrong_binding_or_unsupported_mesh(self):
        for key, value in [
            ("board","M"), ("revision","M"), ("proof_sha256","0"*64), ("archive_sha256","0"*64),
            ("loop","C3_V33"), ("supply.pads",["U1.L1","C4.1"]), ("return.net","BUS1"),
            ("supply.net","GND"), ("bundle.at","J2.2"), ("bundle.common_via",None),
            ("bundle.common_via","v3"), ("bundle.vias.0.span",[1,3]),
            ("bundle.vias.0.xy_mm",[24.700001,20.9]), ("bundle.assume_equipotential",False),
            ("bundle.bus_layers",[2]), ("bundle.bus_layers",[2,3,4]), ("bundle.bus_layers",[5]),
            ("limit_source","  "), ("resistance_source","UNKNOWN"), ("via_uohm",{}),
        ]:
            with self.subTest(key=key):
                data = deepcopy(M4)
                _edit(data, key, value)
                out = current.evaluate(data, self.ctx, self.result)
                self.assertNotEqual(out["status"], "pass")
                self.assertFalse(out["cases"])

    def test_synthetic_native_format_is_not_a_coupon(self):
        marked = dict(self.result, synthetic=True)
        out = current.evaluate(M4, self.ctx, marked)
        self.assertTrue(out["synthetic"])
        self.assertFalse(out["native_verified"])
        self.assertNotIn("两层孔束试片", out["scope"])

    def test_distinct_top_islands_never_count_as_parallel(self):
        data = deepcopy(M4)
        data["bundle"]["vias"].append(dict(id="v3", xy_mm=[16,21.6], span=[1,4]))
        data["via_uohm"]["v3"] = 2000
        out = current.evaluate(data, self.ctx, self.result)
        self.assertEqual(_codes(out), ["OUT_OF_SCOPE"])
        self.assertFalse(out["cases"])

    def test_same_island_bypasses_bundle(self):
        data = deepcopy(M4)
        data.update(loop="SURGE", supply=dict(net="RAW5", pads=["J2.1","D1.1"]),
                    via_uohm={"v0": 2000})
        data["return"]["pads"] = ["D1.2","J2.2"]
        data["bundle"].update(at="D1.2", vias=[dict(id="v0", xy_mm=[4.5,21.2], span=[1,4])])
        out = current.evaluate(data, self.ctx, self.result)
        self.assertEqual(_codes(out), ["OUT_OF_SCOPE"])
        self.assertFalse(out["cases"])


@unittest.skipUnless(GEOMETRY, "需要实铜依赖")
class FixtureTests(unittest.TestCase):
    root = EXAMPLES / "current"

    def test_readable_reconstruction(self):
        from examples.current.generate import samples
        for name, content in samples():
            with self.subTest(file=name):
                self.assertEqual((self.root / name).read_bytes(), content)

    def test_only_third_via_removed(self):
        three = current._coupon(3)
        two = current._coupon(2)
        self.assertEqual(three["vias"].pop()["x"], 3)
        self.assertEqual(two, three)
        from zipfile import ZipFile
        with ZipFile(self.root / "synthetic-3.zip") as a, ZipFile(self.root / "synthetic-2.zip") as b:
            self.assertEqual(a.namelist(), b.namelist())
            for name in a.namelist():
                third = b"X3.00000Y2.00000\n" if name.endswith(".DRL") else b"X300000Y200000D03*\n"
                self.assertEqual(a.read(name).count(third), 1)
                self.assertEqual(a.read(name).replace(third, b""), b.read(name))

    def test_direct_cli_cases(self):
        from emr import main
        for manifest, sidecar, code, issues, expected_cases in [
            ("three", "pass", 0, [], 4),
            ("two", "two-open", 1, ["VIA_OVER"]*2, 3),
            ("two", "unequal", 1, ["VIA_OVER"]*3, 3),
            ("two", "unknown", 1, ["UNKNOWN"], 0),
            ("two", "invalid", 2, ["INPUT_ERROR"], 0),
            ("two", "pass", 1, ["MISMATCH"], 0),
        ]:
            with self.subTest(sample=sidecar, manifest=manifest):
                output = StringIO()
                sidecar_file = self.root / (sidecar + ".json")
                with redirect_stdout(output):
                    actual = main(["inspect", str(self.root / (manifest + ".json")), "--full",
                                   "--current", str(sidecar_file)])
                report = json.loads(output.getvalue())
                self.assertEqual(actual, code, report)
                self.assertTrue(report["synthetic"])
                self.assertFalse(report["native_verified"])
                self.assertFalse(report["release"])
                self.assertNotIn("intake", report["stages"])
                self.assertEqual(report["stages"]["metal"]["status"], "pass")
                stage = report["stages"]["current"]
                self.assertEqual(stage["input_sha256"], sha256(sidecar_file.read_bytes()).hexdigest())
                self.assertEqual(_codes(stage), issues)
                self.assertEqual(len(stage.get("cases", [])), expected_cases)

    def test_cannot_substitute_native_sidecar(self):
        result, ctx = current.fixture(self.root / "two.json")
        report = current.evaluate(M4, ctx, result)
        self.assertEqual(_codes(report), ["MISMATCH"])
        self.assertFalse(report["cases"])

    def test_fixture_schema_and_archive_tampering(self):
        path = self.root / "two.json"
        spec = json.loads(path.read_bytes())
        for update in ({"schema":"inspect-v1"}, {"via_count":2.0}, {"via_count":4},
                       {"board":"M4"}, {"revision":"M4"}, {"archive":"outside.zip"}):
            raw = json.dumps(dict(spec, **update)).encode()
            with self.subTest(fields=update), patch.object(Path, "read_bytes", return_value=raw):
                with self.assertRaises(ValueError):
                    current.fixture(path)
        raw = json.dumps(dict(spec, archive_sha256="0"*64)).encode()
        zip_bytes = (self.root / "synthetic-2.zip").read_bytes()
        with patch.object(Path, "read_bytes", side_effect=[raw, zip_bytes]):
            result, ctx = current.fixture(path)
        self.assertEqual(result["status"], "unknown")
        self.assertNotIn("cam", ctx)
        self.assertFalse(result["native_verified"])


if __name__ == "__main__":
    unittest.main()
