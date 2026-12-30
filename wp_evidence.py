"""Offline, standard-library evidence checks for the two-channel lamp exercise.

No EDA code is executed. Staged checks record a strict failure without suppressing
the separate comparisons of files, netlists, assembly, copper and stencil centres.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from io import BytesIO
import json
import math
import re
from zipfile import BadZipFile, ZipFile

from exports import (_COORDS, _HEADERS, _MIL, _Mismatch, _assembly, _close, _compare_bom,
                     _evidence, _index, _json, _number, _parse_table, _report, _require,
                     _same, _sha)
from layer_capture import screen
from layers import LayerError
import wp_contract as contract


def strict(stage, raw, issue):
    for code, key, result in (("SCH_STRICT", "schDrc", "schStrict"), ("PCB_STRICT", "drc", "pcbStrict")):
        checks = raw[key]
        _require(isinstance(checks, list) and type(raw[result]) is bool, f"{stage} 严格图板检查缺少原值")
        if checks or not raw[result]:
            issue(code, f"{stage} {key} 未清零或严格布尔失败，见原报", stage=stage,
                  count=len(checks), strict=raw[result])
    page = raw["ratlines"]
    count, more, rows = page["total"], page["hasMore"], page["items"]
    _require(type(count) is int and isinstance(rows, list) and count >= len(rows)
             and more is (count > len(rows)), f"{stage} 飞线页缺失或标志异常")
    if count:
        issue("RATLINES", f"{stage} 仍有 {count} 条飞线", stage=stage, count=count, truncated=more)


def _continuous(a, b, numeric=False):
    if isinstance(a, list):
        return isinstance(b, list) and len(a) == len(b) and all(
            _continuous(x, y, numeric) for x, y in zip(a, b))
    if isinstance(a, dict):
        return isinstance(b, dict) and a.keys() == b.keys() and all(
            _continuous(a[k], b[k], k in {"x", "y", "start", "end", "points", "width", "height"})
            for k in a)
    if numeric and type(a) in (float, int):
        return _close(a, b, .0000501)
    return _same(a, b)


def _operations(files, proof, saved, read):
    case = proof["case"]
    _require(case in contract.PARENTS and proof["parent"] == contract.PARENTS[case],
             "板族父版链不符")
    _require(saved["project"] != read["project"], "首存和异目录重开仍为同一会话")
    first,last = proof["save"],proof["reopen"]
    pre = proof["pre_save"]
    _require(isinstance(pre,list) and first["mode"] == last["mode"] == "HALF_OFFLINE"
             and first["tag"] != last["tag"] and last["source_project"] == first["project"]
             and first["source_project"] == (proof["parent_project"] or first["input_project"]),
             "首存来源、父版或重开来源不符")
    _require((not pre and first["source_project"] == first["input_project"])
             or (len(pre)==1 and pre[0]["project"] == first["input_project"]),
             "首存前的工程转换未闭合")
    _require(first["action"] == {"WP":"place","WPT":"adjust","WM":"move","WU":"save","WD":"save"}[case]
             and [step["action"] for step in pre] == {"WM":["m"],"WD":["d"],"WU":["u"]}.get(case,[])
             and first["imported"] is (True if case=="WM" else None),
             "原板建置、手调、增量改动或装配的实际动作不符")
    for label, state in (("save", saved), ("reopen", read)):
        row = proof[label]
        args = _json(files[row["args"]])
        _require(state["issues"] == [], f"{label} 原生操作留有未决报项")
        _require(row["action"] != "capture" if label == "save" else row["action"] == "capture",
                 f"{label} 实际动作为错误阶段")
        _require(type(args["sync"]) is bool and row["imported"] is state["imported"] and
                 ((state["imported"] is (True if args["sync"] else None) and state["schSaved"] is True)
                  if label == "save" else not args["sync"] and state["imported"] is state["schSaved"] is None),
                 f"{label} 导入或保存回执不符")
        _require(args["title"] == state["active"]["name"]
                 and state["board"]["parentProjectUuid"] == state["project"]
                 and state["boardName"] == state["board"]["name"]
                 and state["info"] == state["board"]["schematic"]
                 and state["pageInfo"]["parentSchematicUuid"] == state["info"]["uuid"],
                 f"{label} 图板归属、工程和标题不符")
        if "variant" not in state:
            _require(args["schematic"] == state["info"]["name"] and args["sheet"] == state["pageInfo"]["name"],
                     f"{label} 图页标题与原始参数不符")
        calls = ["constschDrc=awaiteda.sch_Drc.check(true,false,true);",
                 "constschStrict=awaiteda.sch_Drc.check(true,false,false);",
                 "constdrc=awaiteda.pcb_Drc.check(true,false,true);",
                 "constpcbStrict=awaiteda.pcb_Drc.check(true,false,false);",
                 "constratlines=awaiteda.pcb_Document.getRatlines({limit:500});"]
        script = ["".join(line.split()) for line in files[row["operation"]].decode("utf-8-sig").splitlines()]
        _require(all(script.count(call) == 1 for call in calls), f"{label} 未找到成对严检和飞线原始调用")
    for key in ("revision", "variant", "boardName", "wires", "viaCount", "stackup", "pageInfo",
                "boundaries", "isolation", "layers", "signalStates", "rules", "regions", "viaExpansion",
                "layerReadings"):
        _require(_same(saved.get(key), read.get(key)), f"首存与重开 {key} 明细不符")
    for key in ("lines", "vias", "outline", "copper", "notes", "orientation", "silk"):
        first, next_ = saved.get(key, []), read.get(key, [])
        if first or next_:
            _require(_continuous(_index(first, "id"), _index(next_, "id")),
                     f"首存与重开 {key} 的实体、锁态或几何不符")
    for key in ("sheetNetlist", "pcbList"):
        a, b = _json(saved[key]), _json(read[key])
        _require(a.pop("projectId") == saved["project"] and b.pop("projectId") == read["project"]
                 and _same(a, b), f"首存与重开 {key} 网表不符")
    _require(_same(_json(read["sheetNetlist"]), _json(files["JLCEDA.net"])), "重开原图与实导网表不符")


def _compare_nets(label, expected, actual, issue):
    for key in sorted(expected.keys() | actual.keys()):
        if expected.get(key) != actual.get(key) or key not in expected or key not in actual:
            issue("WP_NET", f"{key} 的 {label} 网络与逐盘要求不符", pad=key, source=label,
                  expected=expected.get(key), actual=actual.get(key))


def _logical(ref, keys, names):
    """A common E symbol may map onto the two separate ground lands."""
    if ref in ("Q1", "Q2") and set(names) == {"E", "C"}:
        _require(keys == {"E1": "GND", "E2": "GND", "C": keys["C"]}, f"{ref} 双 E 盘不符")
        return {"E": "GND", "C": keys["C"]}
    return keys


def _protel(raw, symbols, parts, terminals):
    lines = raw.decode("utf-8-sig").splitlines()
    _require(lines[0] == "PROTEL NETLIST 2.0", "Protel2.net 文件头不符")
    start, seen = 1, set()
    expected = defaultdict(Counter)
    while start < len(lines) and lines[start] == "[":
        end = lines.index("]", start)
        fields = lines[start+1:end-2]
        attrs = dict(zip(fields[::2], fields[1::2]))
        _require(lines[end-2:end] == ["", "*"] and len(fields) == 2*len(attrs), "Protel2 属性重复或格式不符")
        ref = attrs["DESIGNATOR"]
        _require(ref in symbols and ref not in seen, f"Protel2 多余位号 {ref}")
        seen.add(ref)
        item, part = symbols[ref], parts[ref]
        device = part["device"]["name"]
        fitted = "yes" if part["bom"] else "no"
        for key, val in (("Designator", ref), ("Unique ID", item["unique"]), ("Device", device),
                         ("PARTTYPE", device), ("FOOTPRINT", part["other"]["Footprint"]),
                         ("Add into BOM", fitted), ("EMR_Fitted", fitted), ("Name", part["name"]),
                         ("Value", part["other"]["Value"]), ("Manufacturer Part", part.get("mpn")),
                         ("EMR_Revision", part["other"]["EMR_Revision"])):
            _require(attrs.get(key) == val, f"Protel2 {ref} {key} 不符")
        names = _index(item["pins"], "number")
        for pin, net in terminals[ref].items():
            if net:
                expected[net][f"{ref}-{pin} {device}-{names[pin]['name']}"] += 1
        start = end + 1
    _require(seen == symbols.keys(), "Protel2 位号缺失")
    found = {}
    while start < len(lines):
        _require(lines[start] == "(", "Protel2 网络分隔符不符")
        end = lines.index(")", start)
        name = lines[start+1].strip()
        _require(end > start + 2 and name not in found, "Protel2 空网或重复网")
        found[name] = Counter(s.strip().rsplit(None, 1)[0] for s in lines[start+2:end])
        start = end + 1
    _require(found == expected, "Protel2 脚、脚名或网络不符")


def _crosscheck(files, read, native, truth, issue):
    symbols = _index(read["details"], "ref")
    parts = _index(read["after"], "ref")
    expected = {key: v["net"] for key, v in truth.items()}
    _compare_nets("物理盘回读", expected, {d["ref"]+"."+d["number"]: d["net"] for d in read["detail"]}, issue)
    sheet, pcb = _json(files["JLCEDA.net"]), _json(read["pcbList"])
    raw = native.pcb.of("PAD_NET")
    observed, terminals = {}, {}
    for ref, item in symbols.items():
        part, uid = parts[ref], item["unique"]
        physical = {key.split(".")[1]: net for key, net in expected.items() if key.startswith(ref+".")}
        logical = terminals[ref] = _logical(ref, physical, [p["number"] for p in item["pins"]])
        pins = _index(item["pins"], "number")
        _require(pins.keys() == logical.keys(), f"{ref} 原图脚号不符")
        for pin, net in logical.items():
            if pins[pin]["noConnect"] is not (net == ""):
                issue("WP_ISOLATION", f"{ref}.{pin} NC / OPEN 不符", pad=ref+"."+pin,
                      expected_no_connect=net=="", actual_no_connect=pins[pin]["noConnect"])
        for kind, goal, got in (
            ("板回读", physical, {n: v["net"] for n, v in _index(part["padNets"], "padNumber").items()}),
            ("原图网表", logical, {n: p["net"] for n, p in sheet["components"][uid]["pinInfoMap"].items()}),
            ("板网表", physical, {n: p["net"] for n, p in pcb["components"][uid]["pinInfoMap"].items()}),
        ):
            _compare_nets(kind, {ref+"."+p: v for p, v in goal.items()},
                          {ref+"."+p: v for p, v in got.items()}, issue)
        for pid, pad in native.docs[part["fp"]].of("PAD").items():
            if not pad["plated"]:
                continue
            key = (part["id"], pad["num"], pid)
            observed[key] = ref+"."+pad["num"]
    seen = {}
    for k, data in raw.items():
        tag, *key = _json(k)
        _require(tag == "PAD_NET" and tuple(key) in observed, f"未知板源脚网 {k}")
        pad = observed[tuple(key)]
        _require(pad not in seen, f"{pad} 重复板源脚网")
        seen[pad] = data["padNet"]
    _compare_nets("板源", expected, seen, issue)
    _protel(files["Protel2.net"], symbols, parts, terminals)

def _schematic(files, read, truth):
    from guard import _documents
    name, = (k for k in files if k.startswith("project/") and k.endswith(".esch2"))
    page, _ = _documents(files[name], "SCH_PAGE")
    _require(page.data["uuid"] == read["pageInfo"]["uuid"], "原图 UUID 不符")
    comps = page.of("COMPONENT")
    symbols = _index(read["details"], "id")
    _require(comps.keys() == symbols.keys(), "原图与实读元件集合不符")
    terminals, nc = {}, set()
    for uid, sym in symbols.items():
        _require([comps[uid]["x"], comps[uid]["y"]] == sym["position"], f"{sym['ref']} 原图位置不符")
        for pin in sym["pins"]:
            point = (pin["x"],pin["y"])
            key = sym["ref"]+"."+pin["number"]
            _require(point not in nc and point not in terminals, f"{key} 原图重合脚")
            if pin["noConnect"]:
                nc.add(point)
            else:
                terminals[point] = truth[key]["net"]
    wires = _index(read["wires"], "id")
    lines = _index(list(page.of("LINE").values()), "lineGroup")
    labels = _index([row for row in page.of("ATTR").values() if row["key"]=="NET"], "parentId")
    _require(wires.keys() == lines.keys() == page.of("WIRE").keys() == labels.keys(), "原图导线、标网或实读集合不符")
    touched = Counter()
    for uid, wire in wires.items():
        seg = lines[uid]
        a, b = (seg["startX"],seg["startY"]), (seg["endX"],seg["endY"])
        _require([*a,*b] == wire["line"] and wire["net"] == labels[uid]["value"],
                 f"{uid} 导线坐标或网络不符")
        if b in terminals:
            a,b = b,a
        _require(terminals.get(a) == wire["net"] and b not in terminals and b not in nc,
                 f"{uid} 原图导线与端脚网络不符")
        touched[a] += 1
    _require(touched == Counter(terminals.keys()), "原图脚与标网导线不一一对应")


def _locator_mask(raw):
    data = raw.decode("utf-8-sig")
    regions = re.findall(r"G36\*(.*?)G37\*",data,re.S)
    _require(len(regions) == data.count("G36*") == data.count("G37*") == 2, "定位孔两块阻焊区域不齐")
    seen = set()
    for block in regions:
        rows = re.findall(r"G01X(-?\d+)Y(-?\d+)D0([12])\*",block)
        _require(len(rows)==513 and rows[0][2]=="2" and all(t[2]=="1" for t in rows[1:]),
                 "定位孔阻焊轮廓格式未知")
        points = [(int(x),int(y)) for x,y,_ in rows]
        origin = points[0][0]-34000
        _require(points[0] == points[-1] and origin in (1011000,1589000) and origin not in seen,
                 "定位孔阻焊位置、重叠或闭合性错误")
        seen.add(origin)
        # One half unit at 5 decimal places plus 0.00005 mil native placement quantization.
        _require(all(abs(x-origin-34000*math.cos(i*math.tau/512)) <= .628 and
                     abs(y-579000+34000*math.sin(i*math.tau/512)) <= .628
                     for i,(x,y) in enumerate(points)), "定位孔阻焊 512 边形与原生不符")


def _plan(case, files, read):
    plan = _json(files["plan.json"])
    _require(plan["case"]==case and plan["probe"] is False and plan["units"] == "mm"
             and plan["board"] == [58,34] and plan["contract"] == contract.TABLE_DIGESTS,
             "实导必须为完整工程，对齐冻结契约")
    _require(plan["sites"] == {k:v["pose"] for k,v in contract.placements(case).items()},
             "计划位置与本态冻结要求不同")
    routes = json.dumps(plan["full_route"], ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False)
    _require(read["revision"]=="WORKLIGHT-A" and read["variant"]==case and
             _sha((routes+"\n").encode("utf-8")) == plan["route_sha256"],
             "工作灯原生系列、案例或路径依据不符")
    return plan



def _angle(value):
    value = _number(value)
    _require(abs(value - round(value)) < 1e-8 and -360 < value < 360 and round(value) % 90 == 0,
             "需要正交且有限的原生旋转角")
    return round(value) % 360


def _absolute(x, y, angle, dx, dy):
    u, v = {0: (dx, dy), 90: (-dy, dx), 180: (-dx, -dy), 270: (dy, -dx)}[angle]
    return x + u, y + v


def _position(row, keys):
    return tuple(_number(row[k]) for k in keys)


def _lands(footprint, ref):
    return {n: p for n, p in footprint["pads"].items() if p["plated"] is True}


def _centre(row):
    return tuple(round(n*100000) for n in row["center_mm"])


def _flashes(data):
    text = data.decode("utf-8-sig")
    found = Counter((int(x), int(y)) for x, y in re.findall(r"G01X(-?\d+)Y(-?\d+)D03\*", text))
    _require("%FSLAX45Y45*%" in text and "%MOMM*%" in text and
             sum(found.values()) == len(re.findall(r"D0?3\*", text)), "未支持的 CAM 单位或闪孔坐标")
    return found


def _stencil(truth, actual, issue):
    expected = Counter(_centre(row) for row in truth.values() if row["paste"])
    by_xy = {_centre(row): key for key, row in truth.items()}
    for pos in sorted((expected-actual) | (actual-expected)):
        ref = by_xy.get(pos, "非焊盘")
        issue("WP_PASTE", f"{ref} 顶膏" + ("漏印" if expected[pos] > actual[pos] else "误印或重印"),
              pad=ref, center_mm=[n/100000 for n in pos], expected=expected[pos], actual=actual[pos])


def _drill_table(data):
    """Only the metric decimal mode, round tools and G85 slots in this CLI profile."""
    lines = data.decode("utf-8-sig").splitlines()
    _require("METRIC,LZ,0000.00000" in lines and "G90" in lines and lines[-1] == "M30", "未知钻表格式")
    tools, hits, tool = {}, Counter(), None
    for line in lines:
        row = re.fullmatch(r"(T\d+)C([0-9.]+)", line)
        if row:
            _require(row[1] not in tools, "钻表重复工具")
            tools[row[1]] = round(float(row[2])*100000)
        elif re.fullmatch(r"T\d+", line):
            tool = tools[line]
        elif line.startswith("X"):
            xy = r"X(-?\d+\.\d+)Y(-?\d+\.\d+)"
            match = re.fullmatch(xy + r"(?:G85" + xy + r")?", line)
            _require(match and tool, "钻表含未知孔槽")
            x, y, u, v = [round(float(s)*100000) if s else None for s in match.groups()]
            _require(u is None or (x == u and v != y), "壳槽须竖直")
            if u is not None:
                y, height = (y+v)/2, tool+abs(y-v)
            else:
                height = tool
            hits[x, y, tool, height] += 1
        else:
            _require(line.startswith(";") or line in {"%", "M48", "M30", "G05", "G90", "METRIC,LZ,0000.00000"},
                     "钻表含不支持的模式")
    return hits


def _cam(data, native, truth, report, issue):
    vias = native.pcb.of("VIA").values()
    via_centres = Counter((round(v["centerX"]*2540), round(v["centerY"]*2540)) for v in vias)
    top = Counter(_centre(row) for row in truth.values()) + via_centres
    bottom = Counter(_centre(row) for row in truth.values() if row["process"] == "HAND") + via_centres
    with ZipFile(BytesIO(data)) as archive:
        for name, expected in (("Gerber_TopLayer.GTL", top), ("Gerber_BottomLayer.GBL", bottom)):
            _require(_flashes(archive.read(name)) == expected, f"{name} 实闪外铜与逐盘、过孔位置不符")
        actual = _flashes(archive.read("Gerber_TopPasteMaskLayer.GTP"))
        _stencil(truth, actual, issue)
        _require("Gerber_BottomPasteMaskLayer.GBP" not in archive.namelist()
                 or not _flashes(archive.read("Gerber_BottomPasteMaskLayer.GBP")), "底面出现膏窗")
        report["实导顶膏数"] = sum(actual.values())
        for row in truth.values():
            row["paste_count"] = actual[_centre(row)]
        for name in ("Gerber_TopSolderMaskLayer.GTS", "Gerber_BottomSolderMaskLayer.GBS"):
            _locator_mask(archive.read(name))
        holes, slots = Counter(), Counter()
        for key, dims in contract.DRILLS.items():
            rows = slots if key.startswith("J1.SH") else holes
            rows[tuple(round(x*100000) for x in dims)] += 1
        drilled = Counter((round(v["centerX"]*2540), round(v["centerY"]*2540),
                           round(v["holeDiameter"]*2540), round(v["holeDiameter"]*2540)) for v in vias)
        for name, expected in (("Drill_PTH_Through.DRL", drilled+slots),
                               ("Drill_PTH_Through_Via.DRL", drilled),
                               ("Drill_NPTH_Through.DRL", holes)):
            _require((name not in archive.namelist() and not expected)
                     or _drill_table(archive.read(name)) == expected, f"{name} 工具、镀性或位置不符")
        report["定位孔"] = {"依据": "原生文件与 NPTH 钻表，API 未单列定位孔",
                            "孔位与直径_mm": {k: v[:3] for k, v in contract.DRILLS.items() if ".NP" in k}}


class _Exercise:
    def __init__(self, files, read, case, report, issue):
        self.files, self.read, self.case = files, read, case
        self.report, self.issue = report, issue
        self.parts = contract.placements(case)
        self.truth = report["逐盘"] = contract.pads(case)
        self.native = None

    def native_board(self, native, layers):
        self.native = native
        _require(layers["copper_order"] == [1, 2], "要求双面铜层")
        _require(set(self.parts) == {item["ref"] for item in self.read["after"]}, "位号集与冻结要求不符")
        _require(layers["holes"]["disk_only"] == ["J1.NP1", "J1.NP2"], "J1 无铜定位孔依据改变，请另行复核")
        _crosscheck(self.files, self.read, native, self.truth, self.issue)
        _schematic(self.files, self.read, self.truth)

    def pnp_fields(self, ref):
        return {"Rotation": str(self.parts[ref]["pose"][2]), "SMD": "No" if ref == "J1" else "Yes"}

    def centres(self, part, loc, footprint, detail, pose):
        ref = part["ref"]
        target = self.parts[ref]
        x, y = _position(loc, ("x", "y"))
        tx, ty, angle = target["pose"]
        layer, rx, ry, a = part["position"]
        _require(layer == loc["layerId"] == 1 and _angle(a) == _angle(loc["angle"]) == angle
                 and _close(rx, x, .00005) and _close(ry, y, .00005)
                 and _close(x*_MIL, tx, .00000128) and _close(y*_MIL, ty, .00000128)
                 and list(pose) == target["pose"], f"{ref} 规划、原生及回读位姿不符")
        _require(part["locked"] is loc["locked"] and part["bom"] is target["fit"]
                 and part.get("mpn", "-") == target["mpn"], f"{ref} 锁态、实装或料号不符")
        lands = _lands(footprint, ref)
        _require(lands.keys() == detail.keys() == set(part["pads"])
                 and len(lands) == len(part["pads"]), f"{ref} 焊盘编号或数量不符")
        centres = {}
        for num, pad in lands.items():
            key = f"{ref}.{num}"
            row, api = self.truth[key], detail[num]
            _require(pad["padAngle"] == pad["padOffsetX"] == pad["padOffsetY"] == 0
                     and pad["specialPad"] == [] and pad["padType"] == "NORMAL"
                     and _angle(api["rotation"]) == angle and api["locked"] is (loc["locked"] or pad["locked"])
                     and api["parent"] == part["id"] and api["plated"] is True
                     and api["offset"] == [0, 0] and api["special"] == [], f"{key} 盘型、所属或角度不符")
            px, py = centres[num] = _absolute(x, y, angle, *_position(pad, ("centerX", "centerY")))
            cx, cy = api["center"]
            _require(_close(px, cx, .05) and _close(py, cy, .05) and
                     all(_close(n*_MIL, w, .00000129) for n, w in zip((px, py), row["center_mm"])),
                     f"{key} 盘心与原生或回读不符")
            row.update(native_id=api["id"], api_mil=api["center"], source_mm=[px*_MIL, py*_MIL],
                       actual_net=api["net"], layer=api["layer"])
            if row["process"] == "HAND":
                hole = pad["hole"]
                _require(pad["layerId"] == 12 and hole["holeType"] == "SLOT" and pad["relativeAngle"] == 90
                         and all(_close(hole[k]*_MIL, w, 2e-9)
                                 for k, w in zip(("height", "width"), contract.DRILLS[key][2:])),
                         f"{key} 镀槽或长短轴错误")
            else:
                _require(pad["layerId"] == 1 and pad["hole"] is None and pad["relativeAngle"] == 0,
                         f"{key} 顶面焊盘层或孔属性不符")
            shape = pad["defaultPad"]
            size = row["size_mm"] if angle % 180 == 0 else row["size_mm"][::-1]
            _require(shape["padType"] == api["shape"][0] == {"rect": "RECT", "circle": "ELLIPSE",
                     "oval": "OVAL"}[row["shape"]] and shape.get("radius", 0) == 0 and
                     all(_close(shape[k]*_MIL, value, 2e-9) and _close(shape[k], api["shape"][i+1], .05)
                         for i, (k, value) in enumerate(zip(("width", "height"), size))),
                     f"{key} 铜盘形状或尺寸不符")
        # The exporter uses the extremes of pad centres. Pin labels sort alphabetically.
        mid = [(max(v)+min(v))/2 for v in zip(*centres.values())]
        first = min(centres)
        return dict(zip(_COORDS, (*mid, x, y, *centres[first])))

def verify(files, proof, forward, *, bom=None):
    case = proof.get("case")
    report = _report()
    report.update(revision=case, release=False, issues=[], 严格检查={}, 版次=case)
    checked = False

    def issue(code, message, **info):
        report["issues"].append(dict(code=code, message=message, **info))
        report["问题"].append(message)
        if forward:
            forward(code, message, **info)

    def run(code, task, *args):
        try:
            return task(*args)
        except LayerError as exc:
            if exc.exit_code == 2:
                exc.report["严格检查"] = report["严格检查"]
                raise
            issue(**exc.issue)
        except _Mismatch as exc:
            issue(code, str(exc))
        except (KeyError, IndexError, TypeError, ValueError, BadZipFile, ArithmeticError, AttributeError,
                RecursionError) as exc:
            info = str(exc)[:120] if isinstance(exc, (KeyError, IndexError, ValueError)) else type(exc).__name__
            issue(code, f"未能核对原件，字段或格式无效（{info}）")

    def check():
        nonlocal checked
        _require(case in contract.PARENTS and proof["schema"] == "native-v1" and proof["release"] is False,
                 "需要未放行的 WP 原生证据")
        _require(files.keys() == proof["files"].keys() and all(
            data and _sha(data) == proof["files"][k] for k, data in files.items()), "收件目录与同版摘要不符")
        saved, read = _json(files["evidence/save.json"]), _json(files["readback.json"])
        _evidence(files, proof, report, wp_issue=issue)
        checked = True
        run("WP_CONTINUITY", _operations, files, proof, saved, read)
        plan = run("WP_PLAN", _plan, case, files, read)
        tables = {name: _parse_table(name, files[name], report, wp=True) for name in _HEADERS}
        _compare_bom(contract.bom(case), tables["bom.csv"], report)
        if bom is not None:
            _compare_bom(bom, tables["bom.csv"], report)
        sample = _Exercise(files, read, case, report, issue)
        run("WP_ASSEMBLY", lambda: _assembly(files, read, tables, report, proof, wp=sample))
        if sample.native is not None:
            if plan:
                from wp_guard import _check_mapping
                run("WP_MAPPING", _check_mapping, sample.native.pcb, case, plan["full_route"], saved, plan, issue)
            run("WP_CAM", screen, files["gerber.zip"], sample.native, report["layers"],
                sum(row["paste"] for row in sample.truth.values()))
            run("WP_CAM", _cam, files["gerber.zip"], sample.native, sample.truth, report, issue)
        report["混装"] = {"J1机贴盘": sorted(k for k in sample.truth if k.startswith("J1.") and sample.truth[k]["paste"]),
                        "J1手焊槽": sorted(k for k in sample.truth if k.startswith("J1.SH")),
                        "J2裸盘": sorted(k for k in sample.truth if k.startswith("J2.")),
                        "说明": "坐标列仅对照实导。混装、吸嘴中心和料带方向须另核。"}

    run("WP_EVIDENCE", check)
    strict_codes = {"SCH_STRICT", "PCB_STRICT", "RATLINES"}
    codes = {i["code"] for i in report["issues"]}
    report["严格判定"] = ("不符" if codes & strict_codes else "通过") if checked else "未证"
    report["对账判定"] = "不符" if codes-strict_codes else "通过"
    report["判定"] = "不符" if codes else "通过"
    if "逐盘" in report:
        expected = {"net","isolation","center_mm","size_mm","shape","process","paste"}
        report["逐盘"] = {key: {"契约预期": {k:v for k,v in row.items() if k in expected},
                                  "本次实读": {k:v for k,v in row.items() if k not in expected}}
                            for key,row in report["逐盘"].items()}
        report["逐盘说明"] = ("契约预期来自独立输入。实读 actual_net、api_mil 和 native_id 来自重开，"
                              "source_mm 来自原生封装与器件位姿，paste_count 来自 GTP 闪孔。"
                              "缺字段表示该项未完成，须连同差异与整组判定查看。")
    return report
