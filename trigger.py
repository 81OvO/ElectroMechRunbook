"""Closed four-layer trigger-board example. Standard library only.

Frozen receipts select the supported captures. Re-evaluate the drawing, both
assembly tables, two placement tables, both netlists and actual stencil even
for the intentionally rejected unmasked control. Never invoke the editor.
"""
from collections import Counter
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import exports as ex
from exports import _require as need, _json, _index, _same
from layer_capture import screen
from layers import LayerError
import wp_evidence as surface

PARENTS = {"AP": None, "AM": "AP", "AD": "AM", "AU": "AM"}
CONTACTS = [f"J{i}" for i in range(1, 6)]
PROFILE = {"assembly": {"non_bom_features": CONTACTS}, "rules": {"clearance": .15, "edge": .50}}
DNP = {"R5", "HL1"}
WINDOWS = sorted(f"{ref}.{pin}" for ref in DNP for pin in (1, 2))
LOCKS = {"J1", "J3", "D1", "D3", "U1", "C1", "R1", "R3"}
CODES = {
    "C1 C2": ("C14663", "CC0603KRX7R9BB104"),
    "C3": ("C19702", "CL10A106KP8NNNC"),
    "U1 U2": ("C7836", "SN74LVC1G17DBVR"),
    "R1 R2": ("C23140", "0603WAF330JT5E"),
    "R3 R4": ("C25804", "0603WAF1002T5E"),
    "R5": ("C21190", "0603WAF1001T5E"),
    "HL1": ("C2286", "KT-0603R"),
    "D1 D2 D3 D4 D5": ("C436349", "TPD1E05U06DPYR"),
}
PARTS = {ref: pair for refs, pair in CODES.items() for ref in refs.split()}


def fitted(case):
    need(case in PARENTS, "四层触发板版次不明")
    return {ref: pair[1] for ref, pair in PARTS.items() if case in ("AP", "AM") or ref not in DNP}


def receipt(case):
    return _json(Path(__file__).with_name("trigger_captures.json").read_bytes())[case]


def stack_view(native, state):
    """The four-layer CLI returned layerReadings rather than a separate signalStates array."""
    rows = {v["id"]: v for v in state["layerReadings"]}
    need(len(rows) == len(state["layerReadings"]), "重复层号")
    signals = [v for v in rows.values() if v["type"] == "SIGNAL"]
    enabled = [v for v in signals if v["layerStatus"]]
    need({v["id"] for v in enabled} == {1, 15, 16, 2} and state["stackup"]["unit"] == "mil",
         "启用铜层或叠层单位不符")
    borders, regions = (_index(state["planeEnd"][k], "id") for k in ("borders", "regions"))
    pcb = native.pcb
    pours, images = pcb.of("POUR"), pcb.of("POURED")
    need(len(pours) == len(images) == 2 and borders.keys() == regions.keys() == pours.keys()
         and {v["layerId"] for v in pours.values()} == {15, 16}, "内层地铜数量或父图元不符")
    for uid, item in pours.items():
        border, region = borders[uid], regions[uid]
        disk = images['["POURED","' + uid + '"]']
        expected = [{"fill": q["fill"], "width": q["strokeWidth"], "path": q["path"]}
                    for q in disk["pourFill"]]
        need(region["parent"] == uid == state["mapping"]["POUR/" + item["name"]]
             and border["layer"] == region["layer"] == item["layerId"]
             and border["net"] == item["netName"] == "GND"
             and border["solid"] == "solid" and item["pourType"]["pourType"] == "SOLID"
             and not border["keep"] and not item["keepIsland"]
             and item["path"] == [border["points"]] and region["fills"] == expected,
             "地铜回读、边界或重铺结果与原生文件不符")
    return dict(state, layers=enabled, signalStates=[[v["id"], v["layerStatus"]] for v in signals])


class Trigger(surface._Exercise):
    """Use the existing rectangular and circular SMD pad and PnP reconciliation."""
    def __init__(self, files, read, case, report, issue):
        self.files, self.read, self.case, self.report, self.issue = files, read, case, report, issue
        plan = _json(files["plan.json"])
        fit = fitted(case)
        need(set(plan["sites"]) == set(PARTS) | set(CONTACTS) and plan["case"] == case
             and plan["probe"] is False and set(plan["locks"]) == LOCKS,
             "位号、锁定范围、版次或试验标志不符")
        self.parts = {ref: dict(pose=pose, sku=PARTS.get(ref, (None, "-"))[0],
                                mpn=PARTS.get(ref, (None, "-"))[1], fit=ref in fit)
                      for ref, pose in plan["sites"].items()}
        self.truth = report["逐盘"] = {
            k: dict(v, center_mm=v["center"], size_mm=v["size"], process="SMD",
                    paste=k.split(".")[0] in fit) for k, v in plan["pads"].items()}
        need(len(self.truth) == 53, "53 处盘位不全")

    def native_board(self, native, layers):
        self.native = native
        need(layers["copper_order"] == [1, 15, 16, 2] and not layers["synthetic"],
             "非预期叠层或无原生证据")
        need(set(self.parts) == _index(self.read["after"], "ref").keys()
             and {p["ref"] for p in self.read["after"] if p["locked"]} == LOCKS,
             "实际位号或原生锁定项不符")
        surface._crosscheck(self.files, self.read, native, self.truth, self.issue)
        surface._schematic(self.files, self.read, self.truth)
        data = self.files["gerber.zip"]
        screen(data, native, layers, sum(p["paste"] for p in self.truth.values()))
        with ZipFile(BytesIO(data)) as z:
            actual = surface._flashes(z.read("Gerber_TopPasteMaskLayer.GTP"))
        expected = Counter(surface._centre(p) for p in self.truth.values() if p["paste"])
        by_position = {surface._centre(p): k for k, p in self.truth.items()}
        for xy in sorted((actual-expected) | (expected-actual)):
            pad = by_position.get(xy, "?")
            self.issue("TRIGGER_PASTE", f"{pad} 顶膏实导与装配意图不符", pad=pad,
                       expected=expected[xy], actual=actual[xy])
        self.report["顶膏"] = dict(expected=sum(expected.values()), actual=sum(actual.values()))

    def pnp_fields(self, ref):
        return {"Rotation": str(self.parts[ref]["pose"][2]), "SMD": "Yes"}


def verify(files, proof, digest, *, bom=None, issue=None):
    case = proof["case"]
    report = dict(ex._report(), revision=case, release=False, issues=[], 版次=case, 严格检查={})

    def finding(code, message, **context):
        report["issues"].append(dict(code=code, message=message, **context))
        report["问题"].append(message)
        if issue:
            issue(code, message, **context)

    try:
        first, last = proof["save"], proof["reopen"]
        saved, read = _json(files["evidence/save.json"]), _json(files["readback.json"])
        need(digest == receipt(case)["proof"] and proof["version"] == "4.1.128.eafc08c8"
             and proof["parent"] == PARENTS[case] and not proof.get("synthetic")
             and proof["release"] is False and proof["files"] == {k: ex._sha(v) for k,v in files.items()},
             "仅支持登记的同版四层原生证据，摘要、文件集或父版不符")
        need(first["source_project"] == (proof["parent_project"] or first["input_project"])
             and first["project"] == last["source_project"] == last["input_project"]
             and saved["project"] != read["project"] and first["tag"] != last["tag"]
             and first["mode"] == last["mode"] == "HALF_OFFLINE"
             and saved["mapping"] == read["mapping"], "原工程、保存与异目录重开链不闭合")
        ex._evidence(files, proof, report, wp_issue=finding)
        tables = {name: ex._parse_table(name, files[name], report, wp=True) for name in ex._HEADERS}
        ex._compare_bom(fitted(case), tables["bom.csv"], report)
        if bom is not None:
            ex._compare_bom(bom, tables["bom.csv"], report)
        ex._assembly(files, read, tables, report, proof, wp=Trigger(files, read, case, report, finding))
    except (ValueError, TypeError, KeyError, IndexError, AttributeError, ArithmeticError, ex._Mismatch) as exc:
        if isinstance(exc, LayerError) and exc.exit_code == 2:
            raise
        finding("INTAKE_TRIGGER", "四层证据校验失败", reason=str(exc))
    report["严格判定"] = "通过" if (len(report["严格检查"]) == 2 and not any(
        row["code"] in ("SCH_STRICT", "PCB_STRICT", "RATLINES") for row in report["issues"])) else "未核过"
    report["对账判定"] = "不符" if any(row["code"] != "TRIGGER_PASTE" for row in report["issues"]) else "通过"
    if not report["问题"]:
        report["判定"] = "通过"
    return report

