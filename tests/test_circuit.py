"""Original low-voltage pin-list exercises. All commands run offline."""

from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import circuit
import emr


EX = Path(__file__).resolve().parents[1] / "examples"


def invoke(*args):
    out = StringIO()
    with redirect_stdout(out):
        rc = emr.main(list(map(str, args)))
    return rc, json.loads(out.getvalue())


def item(ref, value, *pins, fit="yes"):
    return {
        "props": dict(Designator=ref, FootprintName="SMD", Value=value, EMR_Fitted=fit),
        "pinInfoMap": {str(i): dict(name=label, number=str(i), net=net)
                       for i, (label, net) in enumerate(pins, 1)},
    }


class CircuitTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.net, self.bom = self.root / "j.net", self.root / "parts.csv"
        self.dev = {
            "m": item("U12", "MCU", ("VDD", "+5V"), ("VSS", "GND"), ("IO", "SDA"), ("NC", "")),
            "c": item("C3", "0.1uF", ("1", "+5V"), ("2", "GND")),
            "r": item("R8", "4k7", ("1", "SDA"), ("2", "+5V")),
            "s": item("U2", "Sensor", ("VCC", "+5V"), ("GND", "GND"), ("DATA", "SDA")),
        }
        self.rows = ["Designator,Footprint,Value,EMR_Fitted,Voltage,X_mm,Y_mm",
                     "U12,SMD,MCU,yes,,0,0", "C3,SMD,100nF,yes,10V,3,4",
                     "R8,SMD,4700,yes,,1,0", "U2,SMD,Sensor,yes,,3,2"]

    def save(self):
        self.net.write_text(json.dumps(dict(components=self.dev)), encoding="utf-8")
        self.bom.write_text("\n".join(self.rows), encoding="utf-8")

    def run_cli(self, *args):
        self.save()
        return invoke("circuit", self.net, "--bom", self.bom, *args)

    def finding(self, code, level="error"):
        rc, report = self.run_cli()
        self.assertEqual(rc, int(level == "error"), report)
        self.assertEqual(report["status"], level)
        found = [i for i in report["issues"] if i["code"] == code and i["severity"] == level]
        self.assertTrue(found, report)
        return found[0]

    def test_pass_equivalent_units_and_distance_boundary(self):
        rc, result = self.run_cli()
        self.assertEqual((rc, result["status"], result["issues"]), (0, "pass", []))
        self.assertFalse(result["release"])

    def test_power_ground_same_net(self):
        self.dev["m"]["pinInfoMap"]["1"]["net"] = "GND"
        self.assertEqual(self.finding("POWER_SHORT")["net"], "GND")

    def add_protected_port(self):
        self.dev["j"] = item("J7", "USB", ("VBUS", "VBUS"), ("GND", "GND"), ("SDA", "SDA"))
        self.dev["f"] = item("F4", "PTC", ("1", "VBUS"), ("2", "+5V"))
        self.dev["d"] = item("D4", "ESD", ("1", "VBUS"), ("2", "SDA"), ("3", "GND"))
        self.rows.extend(["J7,SMD,USB,yes,,0,1", "F4,SMD,PTC,yes,,1,2", "D4,SMD,ESD,yes,,2,1"])

    def test_ground_not_inferred_as_port_input_when_vdd_shorted(self):
        self.add_protected_port()
        self.dev["m"]["pinInfoMap"]["1"]["net"] = "GND"
        rc, report = self.run_cli()
        self.assertEqual(rc, 1)
        self.assertEqual([(i["code"], i["net"]) for i in report["issues"]], [("POWER_SHORT", "GND")])

    def test_shorted_ground_is_not_a_bus_pullup(self):
        self.add_protected_port()
        self.dev["m"]["pinInfoMap"]["1"]["net"] = "GND"
        self.dev["r"]["pinInfoMap"]["2"]["net"] = "GND"
        rc, report = self.run_cli()
        self.assertEqual(rc, 1)
        self.assertEqual({i["code"] for i in report["issues"]}, {"POWER_SHORT", "PULL_MISSING"})

    def test_short_does_not_hide_unrelated_protection_gap(self):
        self.add_protected_port()
        self.dev["m"]["pinInfoMap"]["1"]["net"] = "GND"
        del self.dev["d"]["pinInfoMap"]["2"]
        rc, report = self.run_cli()
        self.assertEqual(rc, 1)
        self.assertEqual([(i["code"], i["net"]) for i in report["issues"]],
                         [("POWER_SHORT", "GND"), ("ESD_MISSING", "SDA")])

    def test_zero_resistor_short(self):
        self.dev["r"] = item("R8", "0R", ("1", "GND"), ("2", "+5V"))
        self.rows[3] = self.rows[3].replace("4700", "0")
        self.assertEqual(self.finding("POWER_SHORT")["ref"], "R8")

    def test_no_power(self):
        self.dev["m"]["pinInfoMap"]["1"]["net"] = ""
        self.assertEqual(self.finding("IC_POWER")["ref"], "U12")

    def test_no_ground(self):
        self.dev["s"]["pinInfoMap"]["2"]["net"] = ""
        self.assertEqual(self.finding("IC_GROUND")["ref"], "U2")

    def test_absent_power_pin(self):
        del self.dev["m"]["pinInfoMap"]["1"]
        self.finding("IC_POWER")

    def test_isolated_signal(self):
        self.dev["m"]["pinInfoMap"]["3"]["net"] = "SPARE"
        self.assertEqual(self.finding("FLOATING_NET")["net"], "SPARE")

    def test_dnp_cannot_mask_single_pin(self):
        self.dev["m"]["pinInfoMap"]["3"]["net"] = "SPARE"
        self.dev["x"] = item("R19", "2k", ("1", "SPARE"), ("2", "GND"), fit="no")
        self.assertEqual(self.finding("FLOATING_NET")["excluded_dnp"], ["R19"])

    def test_bare_pad_still_counts(self):
        self.dev["m"]["pinInfoMap"]["3"]["net"] = "SPARE"
        self.dev["x"] = item("J19", "Bare pads", ("1", "SPARE"), fit="no")
        self.assertEqual(self.run_cli()[1]["status"], "pass")

    def test_dnp_port_must_not_mask_contact(self):
        self.dev["m"]["pinInfoMap"]["3"]["net"] = "SPARE"
        self.dev["x"] = item("J19", "USB PORT", ("1", "SPARE"), fit="no")
        self.dev["x"]["props"]["DNP"] = "yes"
        self.assertEqual(self.finding("FLOATING_NET")["excluded_dnp"], ["J19"])

    def test_explicit_dnp_beats_pad_description(self):
        self.dev["m"]["pinInfoMap"]["3"]["net"] = "SPARE"
        self.dev["x"] = item("J19", "Bare pads", ("1", "SPARE"), fit="no")
        self.dev["x"]["props"]["DNP"] = "yes"
        self.finding("FLOATING_NET")

    def test_generic_port_description_is_insufficient(self):
        self.dev["m"]["pinInfoMap"]["3"]["net"] = "SPARE"
        self.dev["x"] = item("J19", "USB PORT", ("1", "SPARE"), fit="no")
        self.finding("FLOATING_NET")

    def test_explicit_nc_net(self):
        self.dev["m"]["pinInfoMap"]["3"]["net"] = "NC"
        self.assertEqual(self.run_cli()[1]["status"], "pass")

    def test_explicit_nc_attribute(self):
        self.dev["m"]["pinInfoMap"]["4"].update(name="P2", props={"NO_CONNECT": "yes"})
        self.assertEqual(self.run_cli()[1]["status"], "pass")

    def test_nc_wired_to_real_net(self):
        self.dev["m"]["pinInfoMap"]["4"]["net"] = "SDA"
        self.finding("NC_CONNECTED")

    def test_unmarked_pin_needs_manual_review(self):
        self.dev["m"]["pinInfoMap"]["4"]["name"] = "SPARE"
        self.assertEqual(self.finding("UNMARKED_PIN", "warn")["pins"], ["4"])

    def test_dnp_decoupling_not_counted(self):
        self.dev["c"]["props"]["EMR_Fitted"] = "no"
        self.rows.pop(2)
        self.finding("DECOUPLING_MISSING")

    def test_wrong_capacitor_return(self):
        self.dev["c"]["pinInfoMap"]["2"]["net"] = "SDA"
        self.finding("DECOUPLING_MISSING")

    def test_distance_advisory(self):
        self.rows[2] = self.rows[2].replace(",3,4", ",6,8")
        self.assertEqual(self.finding("DECOUPLING_FAR", "warn")["actual_mm"], 10)

    def test_distance_override(self):
        rc, report = self.run_cli("--max-decoupling-mm", 4)
        self.assertEqual(rc, 0)
        self.assertEqual(report["issues"][0]["rule_mm"], 4)

    def test_nan_distance_rejected(self):
        self.assertEqual(self.run_cli("--max-decoupling-mm", "NaN")[0], 2)

    def test_partial_coordinates(self):
        self.rows[2] = self.rows[2].replace(",3,4", ",,")
        self.finding("DISTANCE_UNKNOWN", "warn")

    def test_pull_down_does_not_pull_bus_high(self):
        self.dev["r"]["pinInfoMap"]["2"]["net"] = "GND"
        self.assertEqual(self.finding("PULL_MISSING", "warn")["net"], "SDA")

    def test_open_drain_advisory(self):
        self.dev["s"]["pinInfoMap"]["3"].update(name="OPEN_DRAIN", net="INT")
        self.dev["m"]["pinInfoMap"]["3"]["net"] = "INT"
        self.dev.pop("r")
        self.rows.pop(3)
        self.assertEqual(self.finding("PULL_MISSING", "warn")["net"], "INT")

    def test_dnp_pull(self):
        self.dev["r"]["props"]["EMR_Fitted"] = "no"
        self.rows.pop(3)
        self.finding("PULL_MISSING", "warn")

    def add_usb(self):
        self.dev["j"] = item("J3", "USB", ("VBUS", "+5V"), ("D+", "SDA"), ("GND", "GND"))
        self.rows.append("J3,SMD,USB,yes,,0,0")

    def test_usb_no_clamp(self):
        self.add_usb()
        self.assertEqual(self.finding("ESD_MISSING", "warn")["ref"], "J3")

    def test_usb_no_fuse(self):
        self.add_usb()
        self.assertEqual(self.finding("FUSE_MISSING", "warn")["net"], "+5V")

    def test_unrelated_protection(self):
        self.add_usb()
        self.dev["d"] = item("D10", "TVS", ("A", "GND"), ("K", "+5V"))
        self.rows.append("D10,SMD,TVS,yes,,1,1")
        self.assertEqual(self.finding("ESD_MISSING", "warn")["nets"], ["SDA"])

    def test_led_without_limit(self):
        self.dev["d"] = item("LED7", "amber", ("A", "+5V"), ("K", "GND"))
        self.rows.append("LED7,SMD,amber,yes,,2,2")
        self.assertEqual(self.finding("LED_LIMIT_MISSING", "warn")["ref"], "LED7")

    def test_led_with_limit(self):
        self.dev["d"] = item("LED7", "amber", ("A", "AN"), ("K", "GND"))
        self.dev["l"] = item("R7", "510", ("1", "AN"), ("2", "+5V"))
        self.rows.extend(["LED7,SMD,amber,yes,,2,2", "R7,SMD,510,yes,,2,3"])
        self.assertEqual(self.run_cli()[1]["status"], "pass")

    def test_dnp_stub_does_not_bypass_led_series_resistor(self):
        self.dev["d"] = item("LED7", "amber", ("A", "AN"), ("K", "GND"))
        self.dev["l"] = item("R7", "510", ("1", "AN"), ("2", "+5V"))
        self.dev["x"] = item("R19", "2k", ("1", "AN"), ("2", "GND"), fit="no")
        self.rows.extend(["LED7,SMD,amber,yes,,2,2", "R7,SMD,510,yes,,2,3"])
        self.assertEqual(self.run_cli()[1]["status"], "pass")

    def test_dnp_disagreement(self):
        self.rows[2] = self.rows[2].replace("yes", "no")
        self.finding("DNP_MISMATCH")

    def test_missing_bom_ref(self):
        self.rows.pop(3)
        self.assertEqual(self.finding("BOM_MISSING")["ref"], "R8")

    def test_unexpected_bom_ref(self):
        self.rows.append("R9,SMD,510,yes,,2,3")
        self.finding("BOM_EXTRA")

    def test_repeated_bom_ref(self):
        self.rows.append(self.rows[3])
        self.finding("BOM_DUPLICATE")

    def test_repeated_netlist_ref(self):
        self.dev["dup"] = deepcopy(self.dev["c"])
        self.finding("NETLIST_DUPLICATE")

    def test_wrong_package(self):
        self.rows[2] = self.rows[2].replace("SMD", "TH")
        self.finding("FOOTPRINT_MISMATCH")

    def test_wrong_value(self):
        self.rows[2] = self.rows[2].replace("100nF", "100pF")
        self.finding("VALUE_MISMATCH")

    def test_invalid_capacitance(self):
        self.dev["c"]["props"]["Value"] = "0uF"
        self.finding("VALUE_INVALID")

    def test_negative_resistance(self):
        self.rows[3] = self.rows[3].replace("4700", "-1")
        self.finding("VALUE_INVALID")

    def test_underrated(self):
        self.rows[2] = self.rows[2].replace("10V", "4V")
        self.assertEqual(self.finding("UNDERVOLTAGE")["rail_v"], 5)

    def test_embedded_voltage_independent_of_bom(self):
        self.dev["c"]["props"]["Value"] = "100nF 2.5V"
        self.assertEqual(self.finding("UNDERVOLTAGE")["rated_v"], 2.5)

    def test_unknown_fitted_state(self):
        self.rows[2] = self.rows[2].replace("yes", "?")
        self.assertEqual(self.run_cli()[0], 2)

    def test_missing_net_input(self):
        self.dev["m"]["pinInfoMap"]["1"].pop("net")
        self.assertEqual(self.run_cli()[0], 2)

    def test_empty_bom(self):
        self.rows = self.rows[:1]
        self.assertEqual(self.run_cli()[0], 2)

    def test_protel_simple_block(self):
        self.net.write_text("[\nR1\nSMD\n1k\n]\n[\nR2\nSMD\n1k\n]\n(\nA\nR1-1\nR2-1\n)\n(\nB\nR1-2\nR2-2\n)\n", encoding="utf-8")
        self.bom.write_text('Designator,Footprint,Value,Quantity\n"R1,R2",SMD,1k,2\n', encoding="utf-8")
        self.assertEqual(circuit.run(self.net, self.bom)["status"], "pass")

    def test_protel_pin_in_two_nets(self):
        self.save()
        self.net.write_text("[\nR8\nSMD\n4k7\n]\n(\nA\nR8-1\n)\n(\nB\nR8-1\n)\n", encoding="utf-8")
        self.assertEqual(invoke("circuit", self.net, "--bom", self.bom)[0], 2)

    def test_native_worklight(self):
        d = EX / "WP/native"
        report = circuit.run(d / "project/project.eprj3", d / "bom.csv")
        self.assertEqual(report["status"], "warn")
        self.assertEqual({i["net"] for i in report["issues"]}, {"KEY_N", "NRST"})

    def test_trigger_consistency(self):
        d = EX / "AD/native"
        for file in ("JLCEDA.net", "Protel2.net", "project/project.eprj3"):
            result = circuit.run(d / file, d / "bom.csv")
            self.assertEqual(result["status"], "pass")
            self.assertEqual(result["summary"]["components"], 21)

    def test_native_unsupported_index(self):
        path = self.root / "x.eprj3"
        path.write_text("{}", encoding="utf-8")
        self.assertEqual(invoke("circuit", path, "--bom", self.bom)[0], 2)

    def check_command(self, *opts):
        return invoke("check", EX / "plans/M.json", "--project", EX / "M/native/project/project.eprj3", *opts)

    def test_check_incomplete_options(self):
        self.assertEqual(self.check_command("--bom", self.bom)[0], 2)

    def test_check_error_gate(self):
        self.rows.pop()
        self.save()
        rc, result = self.check_command("--circuit", self.net, "--bom", self.bom)
        self.assertEqual(rc, 1)
        self.assertEqual(result["板图对账"]["判定"], "通过")
        self.assertEqual(result["circuit"]["status"], "error")

    def test_check_advisory(self):
        self.add_usb()
        self.save()
        rc, result = self.check_command("--circuit", self.net, "--bom", self.bom)
        self.assertEqual((rc, result["检查结果"]), (0, "警告"))

    def render(self, report):
        path = self.root / "result.json"
        path.write_text(json.dumps(report), encoding="utf-8")
        return invoke("report", "--circuit", path, "--output", self.root / "result.html")

    def test_report_rejects_forged_pass(self):
        self.rows.pop()
        _, report = self.run_cli()
        report.update(status="pass", 检查结果="通过")
        self.assertEqual(self.render(report)[0], 2)

    def test_report_rejects_severity_downgrade(self):
        self.rows.pop()
        _, report = self.run_cli()
        for issue in report["issues"]:
            issue["severity"] = "warn"
        report["summary"].update(error=0, warn=len(report["issues"]))
        report.update(status="warn", 检查结果="警告")
        self.assertEqual(self.render(report)[0], 2)

    def test_report_rejects_mismatched_counts(self):
        _, report = self.run_cli()
        report["summary"]["error"] = 1
        self.assertEqual(self.render(report)[0], 2)

    def test_report_errors_visible(self):
        self.rows.pop()
        self.assertEqual(self.render(self.run_cli()[1])[0], 1)
        page = (self.root / "result.html").read_text(encoding="utf-8")
        self.assertIn("BOM_MISSING", page)
        self.assertIn("硬缺陷", page)

    def test_report_escapes_net_name(self):
        self.dev["m"]["pinInfoMap"]["3"]["net"] = "<script>"
        self.assertEqual(self.render(self.run_cli()[1])[0], 1)
        page = (self.root / "result.html").read_text(encoding="utf-8")
        self.assertIn("&lt;script&gt;", page)
        self.assertNotIn("<script>", page)
