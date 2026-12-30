"""Bind a native layer view to the saved and reopened capture, without CAD dependencies."""
from __future__ import annotations

from collections import Counter
from hashlib import sha256
from io import BytesIO
import json
import math
import re
from zipfile import BadZipFile, ZipFile

from layers import LayerError, check_hole_fields, read_native

_VIA_VIEW = {"id", "net", "x", "y", "diameter", "holeDiameter", "viaType", "blind", "locked", "adjacent"}


def _require(ok, code, message, **info):
    if not ok:
        raise LayerError(code, message, **info)


def _index(items, label):
    _require(isinstance(items, list), "LAYER_INVENTORY", f"没有 {label} 清单")
    rows = {item["id"]: item for item in items}
    _require(len(rows) == len(items), "DUPLICATE_ID", f"{label} 含重复 ID")
    return rows


def _close(first, second):
    return type(first) in (int, float) and type(second) in (int, float) and abs(first-second) <= 0.000051


def _check_layer(doc, uid, actual, stage):
    head, body = doc.objects[uid]
    _require(type(actual) is int, "LAYER_TYPE", f"{stage} 层号必须为整数", kind=head["type"],
             id=uid, actual=actual, exit_code=2)
    _require(body["layerId"] == actual, "LAYER_MISMATCH", f"原生层与 {stage} 不符",
             kind=head["type"], id=uid, expected=body["layerId"], actual=actual)


def _stack(pcb, state):
    enabled = {k for k, row in pcb.layers.items()
               if row["layerType"] in ("TOP", "BOTTOM", "SIGNAL") and row["use"]}
    order = [1, *range(15, 13 + len(enabled)), 2]
    if "stackup" not in state:
        _require(enabled == {1, 2} and not pcb.of("LAYER_PHYS") and
                 "layers" not in state and "signalStates" not in state,
                 "LAYER_TABLE", "平面板缺少双面铜层证据或额外层没有叠层依据")
        return order
    stack = state["stackup"]["layers"]
    physical = pcb.of("LAYER_PHYS")
    _require(len(stack) == len(physical) == len({row["layerId"] for row in stack}),
             "LAYER_TABLE", "物理叠层数量不符")
    for row in stack:
        layer = row["layerId"]
        key = json.dumps(["LAYER_PHYS", layer], separators=(",", ":"))
        _require(type(layer) is int and layer in pcb.layers and key in physical
                 and physical[key]["zIndex"] == row["zIndex"]
                 and pcb.layers[layer]["layerType"] == row["layerType"],
                 "LAYER_TABLE", "缺少物理层或原生层类型、顺序不符", id=key)
    ordered = [row["layerId"] for row in stack if row["kind"] == "copper"]
    layers = _index(state["layers"], "铜层")
    statuses = state["signalStates"]
    _require(all(type(i) is int and type(v) is int and v in (0, 1) for i, v in statuses)
             and len(dict(statuses)) == len(statuses) and set(order) == enabled == layers.keys()
             and enabled == {i for i, use in statuses if use} and ordered == order
             and all(type(i) is int for i in ordered)
             and all(type(i) is int and row["type"] == "SIGNAL" and type(row["layerStatus"]) is int
                     and row["layerStatus"] == 1 and row["name"] == pcb.layers[i]["layerName"]
                     for i, row in layers.items()), "LAYER_TABLE", "原生启用铜层与实读叠层不符")
    return order


def _wp_locators(fp, item):
    """Verify two actual unplated circles and both locked 512-edge mask regions."""
    fills = fp.of("FILL")
    if not fills:
        return []
    _require(item["ref"] == "J1" and len(fills) == 6 and item["locked"] is True,
             "HOLE_INVENTORY", "WP 独立定位孔及阻焊应仅在已锁 J1", id=item["id"])
    accepted = set()
    for uid, body in fills.items():
        path, = body["path"]
        layer = body["layerId"]
        _require(not body["isBridgingCopper"] and body["networkList"] == [] and body["preNet"] == ""
                 and body["refs"] == [None] and body["locked"] is True and body["netName"] == ""
                 and body["fillStyle"] == "SOLID" and body["width"] == .2 and layer in (5, 6, 12),
                 "HOLE_INVENTORY", "定位孔或掩膜含其他图元、未锁或非实心", id=uid)
        if layer == 12:
            _require(len(path) == 4 and path[0] == "CIRCLE" and path[2] == 0
                     and abs(path[3]*.0254-.3) < 2e-9 and abs(abs(path[1])*.0254-2.89) < 2e-9,
                     "HOLE_INVENTORY", "独立无铜孔须为原位 0.60 mm 圆孔", id=uid)
            side = -1 if path[1] < 0 else 1
        else:
            _require(len(path) == 1027 and path[2] == "L", "HOLE_INVENTORY", "未知定位孔阻焊路径", id=uid)
            side = -1 if path[0] < 0 else 1
            coords = path[:2]+path[3:]
            _require(all(abs(x*.0254-side*2.89-.34*math.cos(i*math.tau/512)) < 2e-9
                         and abs(y*.0254-.34*math.sin(i*math.tau/512)) < 2e-9
                         for i, (x, y) in enumerate(zip(coords[::2], coords[1::2]))),
                     "HOLE_INVENTORY", "定位孔的阻焊边界与 0.68 mm 的 512 边形不符", id=uid)
        accepted.add((layer, side))
    _require(len(accepted) == 6, "HOLE_INVENTORY", "定位孔或两面阻焊重缺")
    return ["J1.NP1", "J1.NP2"]


def _inventory(native, state, stage):
    pcb = native.pcb
    wp = native.revision in ("WP", "WPT", "WM", "WD", "WU")
    if wp:
        readings = _index(state["layerReadings"], stage + "/layerReadings")
        _require(all(type(k) is int and type(d["layerStatus"]) is int for k, d in readings.items())
                 and {k for k, d in readings.items() if d["type"] == "SIGNAL" and d["layerStatus"]} == {1, 2}
                 and all(readings[k]["name"] == pcb.layers[k]["layerName"]
                         and readings[k]["layerStatus"] == 1 and pcb.layers[k]["use"] is True
                         for k in (1, 2, 3, 5, 6, 7, 11, 12)),
                 "LAYER_TABLE", f"{stage} 活动层与 WP 双层要求不符")
    check_hole_fields(state)
    for kind, bucket in (("LINE", "lines"), ("FILL", "copper"), ("POLY", "outline"),
                         ("COMPONENT", "after"), ("STRING", "notes")):
        objects = pcb.of(kind)
        rows = _index(state.get(bucket, []), stage + "/" + bucket)
        _require(objects.keys() == rows.keys(), "LAYER_INVENTORY", f"{stage} 的 {kind} 清单不符")
        for uid, row in rows.items():
            _check_layer(pcb, uid, row["position"][0] if kind == "COMPONENT" else row["layer"], stage)
    labels = {k for k, v in pcb.of("ATTR").items() if v["valueVisible"] or v["keyVisible"]}
    visible = _index(state["silk"] + state.get("orientation", []), stage + "/silk")
    _require(labels == visible.keys(), "LAYER_INVENTORY", f"{stage} 的可见丝印清单不符")
    for uid, row in visible.items():
        _check_layer(pcb, uid, row["layer"], stage)
    detail = _index(state["detail"], stage + "/detail")
    placed = _index(state["after"], stage + "/after")
    counts = Counter(vias=len(pcb.of("VIA")), plated_pads=0, nonplated_pads=0)
    disk_only = []
    for uid, item in placed.items():
        check_hole_fields(item)
        fp = native.docs[item["fp"]]
        if wp:
            nonpins = _wp_locators(fp, item)
            disk_only.extend(nonpins)
            counts["nonplated_pads"] += len(nonpins)
        locators = _index(item.get("locators", []), stage + "/locators")
        _require(fp.data["docType"] == "FOOTPRINT", "LAYER_INVENTORY", f"{stage} 的封装无效", id=uid)
        for pid, pad in fp.of("PAD").items():
            inventory = detail
            if pad["hole"] is not None:
                counts["plated_pads" if pad["plated"] else "nonplated_pads"] += 1
                if not pad["plated"]:
                    inventory = locators
            view = inventory.pop(uid + pid, None)
            # In this two-layer API, getAllPinsByPrimitiveId omits the two bare,
            # non-electrical locating holes. Do not invent a matching API row.
            if wp and not view and pad["plated"] is False:
                from wp_contract import DRILLS
                key = item["ref"] + "." + pad["num"]
                hole = pad["hole"]
                _require(key in ("J1.NP1", "J1.NP2") and key not in disk_only and pad["layerId"] == 12
                         and pad["defaultPad"] is None and pad["locked"] is True and not pad["specialPad"]
                         and pad["netName"] == "" and pad["relativeAngle"] == 0 and hole["holeType"] == "ROUND"
                         and all(abs(hole[k]*.0254-.6) < 2e-9 for k in ("width", "height"))
                         and all(abs(pad["center"+k]*.0254+x-y) < 2e-9
                                 for k, x, y in zip("XY", (13, 5.79), DRILLS[key]))
                         and pad["topPasteExpansion"] is pad["bottomPasteExpansion"] is None
                         and all(abs(pad[k+"SolderExpansion"]*.0254-.04) < 2e-9 for k in ("top", "bottom")),
                         "HOLE_INVENTORY", f"{stage} 定位孔须按板源原值另核", id=pid, pad=key)
                disk_only.append(key)
                continue
            _require(view, "LAYER_INVENTORY", f"{stage} 物理盘缺失", id=uid + pid)
            try:
                _check_layer(fp, pid, view["layer"], stage)
                check_hole_fields(view, "hole")
                hole = pad["hole"]
                shown = view.get("hole")
                if hole is None:
                    _require(shown is None, "HOLE_INVENTORY", f"{stage} 为无孔盘增加了孔槽",
                             id=uid + pid, actual=shown)
                    paste_layer = 7 if pad["layerId"] == 1 else 8
                    _require(not item["bom"] or fp.layers.get(paste_layer, {}).get("use") is True,
                             "LAYER_INACTIVE", f"{stage} 的实装贴片盘需启用封装膏层", layer=paste_layer)
                else:
                    axes = ("width", "height")
                    if wp and hole["holeType"] == "SLOT":
                        _require(pad["relativeAngle"] == view["relativeAngle"] == 90 and pad["locked"] is True
                                 and view["locked"] is True and hole["width"] > hole["height"],
                                 "HOLE_INVENTORY", f"{stage} 槽角或长短轴错误", id=uid + pid)
                        axes = ("height", "width")
                    _require(isinstance(shown, list) and len(shown) == 3 and shown[0] == hole["holeType"]
                             and all(type(n) in (int, float) and n > 0 and abs(n - hole[k]) <= 0.050001
                                     for n, k in zip(shown[1:], axes))
                             and view.get("plated") is pad["plated"], "HOLE_INVENTORY",
                             f"{stage} 的孔型、孔径或金属化状态不符", id=uid + pid, actual=shown)
            except LayerError as error:
                native.locate(error, fp.numbers[pid], fp, kind="PAD", id=pid, placed_id=uid+pid,
                              pad=item["ref"] + "." + pad["num"])
                raise
        _require(not locators, "HOLE_INVENTORY", f"{stage} 有多余定位孔", id=uid)
    _require(not detail, "LAYER_INVENTORY", f"{stage} 有多余物理盘")
    vias = _index(state.get("vias", []), stage + "/vias")
    _require(type(state.get("viaCount")) is int and state["viaCount"] == counts["vias"]
             and pcb.of("VIA").keys() == vias.keys(), "HOLE_INVENTORY", f"{stage} 的孔数或过孔清单不符")
    for uid, via in vias.items():
        # Adjacent track records have their own layer. A through via itself
        # cannot also declare a layer, alternate span or unknown drill mode.
        _require(via.keys() <= _VIA_VIEW, "LAYER_SPAN", f"{stage} 贯通过孔含未支持字段",
                 id=uid, kind="VIA", fields=sorted(via.keys() - _VIA_VIEW))
        body = pcb.objects[uid][1]
        _require(type(via.get("viaType")) is int and via["viaType"] == 0 and via.get("blind") == ""
                 and _close(via["x"], body["centerX"]) and _close(via["y"], body["centerY"])
                 and via["net"] == body["netName"] and
                 all(type(body.get(k)) in (int, float) and body[k] > 0 for k in ("viaDiameter", "holeDiameter"))
                 and body["viaDiameter"] > body["holeDiameter"], "LAYER_SPAN",
                 f"{stage} 的过孔孔型、孔位或跨层不符", id=uid, kind="VIA")
    if wp:
        _require(counts["plated_pads"] == 4 and counts["nonplated_pads"] == 2,
                 "HOLE_INVENTORY", f"{stage} WP 槽和定位孔数量不符")
    return dict(counts, total=sum(counts.values()), **({"disk_only": sorted(disk_only)} if wp else {}))


def capture(files, index, proof, plan, saved, rb):
    """Bind exact bytes to the active PCB, each footprint and both API inventories."""
    (name,) = [n for n in files if n.startswith("project/pcb/") and n.endswith(".epcb2")]
    active = rb["active"]["uuid"]
    native = read_native(files[name], active, name=name, revision=proof["case"],
                         metadata=index["profile"]["pcbs"][active], cli=proof["version"])
    try:
        if proof["case"] in ("AP", "AM", "AD", "AU"):
            from trigger import stack_view
            saved, rb = [stack_view(native, row) for row in (saved, rb)]
            plan = dict(plan, vias=[dict(at=[v["x"], v["y"]], net=v["net"])
                                    for v in plan["objects"].values() if v["kind"] == "VIA"])
        order = _stack(native.pcb, rb)
        holes = _inventory(native, rb, "reopen")
        _require(_stack(native.pcb, saved) == order and _inventory(native, saved, "save") == holes and
                 isinstance(plan.get("vias"), list) and len(plan["vias"]) == holes["vias"],
                 "HOLE_INVENTORY", "设计、原生文件、首存和重开的孔清单不一致")
        _require(all(set(v) == {"net", "at"} for v in plan["vias"]), "LAYER_SPAN",
                 "设计过孔清单含未知跨层字段或定位不完整")
        _require(not holes["total"] or native.pcb.layers.get(12, {}).get("use") is True,
                 "LAYER_INACTIVE", "贯通孔需要活动的多层定义")
        rules = ("drill", "hole_gap", "npth_gap") if "layers" in plan else ()
        check_hole_fields(plan, *rules)
        report = native.receipt()
        bindings = {k: sha256(files[k]).hexdigest() for k in
                    ("project/project.eprj3", "plan.json", "evidence/save.json", "readback.json")}
        report.update(copper_order=order, holes=holes, cli_version=proof["version"], evidence=bindings,
                      synthetic=bool(report["synthetic"] or proof.get("synthetic")
                                     or proof["version"].endswith("+synthetic")))
        return native, report
    except LayerError as error:
        if "file" not in error.issue:
            pcb = native.pcb
            native.locate(error, pcb.numbers.get(error.issue.get("id"), pcb.line), pcb)
        raise


_PTH, _NPTH, _VIA = ("Drill_PTH_Through.DRL", "Drill_NPTH_Through.DRL", "Drill_PTH_Through_Via.DRL")
_PASTE = "Gerber_TopPasteMaskLayer.GTP"
_TOP, _BOTTOM = "Gerber_TopLayer.GTL", "Gerber_BottomLayer.GBL"


def _drills(archive, holes):
    expected = {_PTH: holes["vias"] + holes["plated_pads"], _NPTH: holes["nonplated_pads"]}
    names = set(archive.namelist())
    if _VIA in names:
        expected[_VIA] = holes["vias"]
    for name in names:
        if name.lower().startswith(("drill_", "drill.", "pth_", "npth_")) or name.lower().endswith(
                (".drl", ".xln", ".exc", ".exl", ".ncd", ".nc", ".tap")):
            _require(name in expected, "DRILL_UNKNOWN", "钻表文件名不在已知范围", member=name)
    for name, count in expected.items():
        if name not in names:
            _require(count == 0, "DRILL_MISSING", "有孔却缺同版钻表", member=name, expected=count)
            continue
        _require(count > 0, "DRILL_MISMATCH", "孔清单中无此类孔却有钻表", member=name)
        lines = archive.read(name).decode("utf-8-sig").splitlines()
        plating = "NON_PLATED" if name == _NPTH else "PLATED"
        label = name[6:-4]
        _require([s for s in lines if s.startswith(";TYPE=")] == [";TYPE=" + plating]
                 and [s for s in lines if s.startswith(";Layer:")] == [";Layer: " + label]
                 and sum(s.startswith("X") for s in lines) == count, "DRILL_MISMATCH",
                 "本版孔清单与钻表孔数或孔型不符", member=name, expected=count)
    return {name: n for name, n in expected.items() if name in names}


def _plots(archive, expected, order, report):
    names = archive.namelist()
    _require(len(set(names)) == len(names) and all("/" not in n and "\\" not in n for n in names),
             "CAM_MIX", "制造包成员路径或重名异常")
    roles = {_TOP: "TOP", _BOTTOM: "BOTTOM"}
    for n in range(1, len(order) - 1):
        roles[f"Gerber_InnerLayer{n}.G{n}"] = f"InnerLayer{n}"
    copper = {n for n in names if re.search(r"\.(?:GTL|GBL|G\d+)$", n, re.I)}
    _require(copper == roles.keys(), "COPPER_LAYER", "制造包铜层清单与实读叠层不符")
    if expected:
        _require(_PASTE in names, "PASTE_MISSING", "有应印焊盘却缺顶膏层", expected=expected)
    if _PASTE in names:
        roles[_PASTE] = "TOP_PASTE_MASK"
    # A disabled layer may still have an empty CLI plot. A drawing, opening
    # or declared use requires an enabled layer in the active PCB table.
    films = {"GTO": (3, "TOP_SILK"), "GBO": (4, "BOT_SILK"),
             "GTS": (5, "TOP_SOLDER_MASK"), "GBS": (6, "BOT_SOLDER_MASK"),
             "GTP": (7, "TOP_PASTE_MASK"), "GBP": (8, "BOT_PASTE_MASK"),
             "GKO": (11, "OUTLINE")}
    needs = {5, 11}
    if expected:
        needs.add(7)
    if report["holes"]["plated_pads"] or report["holes"]["nonplated_pads"]:
        needs.add(6)
    for extension, (number, role) in films.items():
        found = [name for name in names if name.upper().endswith("." + extension)]
        _require(len(found) <= 1, "CAM_LAYER", "同一用途出现多份绘图", members=found)
        if found:
            roles[found[0]] = role
        if number not in report["enabled_layers"]:
            lines = archive.read(found[0]).decode("utf-8-sig").splitlines() if found else []
            drawn = any(re.search(r"D0?[13]\*", s) for s in lines if not s.lstrip().startswith(("G04", "%")))
            _require(not drawn and number not in needs, "LAYER_INACTIVE",
                     "原生层未启用但存在绘制内容或明确工艺需求",
                     layer=number, role=role, member=found[0] if found else None)
    if "Gerber_DrillDrawingLayer.GDD" in names:
        roles["Gerber_DrillDrawingLayer.GDD"] = "DrillDrawingLayer"
    for name, role in roles.items():
        data = archive.read(name).decode("utf-8-sig")
        headers = [s for s in data.splitlines() if s.startswith("G04 Layer:")]
        _require(headers == [f"G04 Layer: {role}*"], "CAM_LAYER", "文件名与绘图层名不符", member=name)
    return roles


def _batch(archive, members, report):
    stamps = set()
    for name in members:
        drill = name.endswith(".DRL")
        prefix = ";EasyEDA Pro Client v" if drill else "G04 EasyEDA Pro v"
        lines = archive.read(name).decode("utf-8-sig").splitlines()
        tags = [s[len(prefix):].removesuffix("*") for s in lines if s.startswith(prefix)]
        _require(len(tags) == 1 or not tags and report["cli_version"].endswith("+synthetic"),
                 "CAM_MIX", "缺少唯一的导出版本和批次", member=name)
        stamps.add(tags[0] if tags else None)
    _require(len(stamps) == 1, "CAM_MIX", "制造包各层与钻表导出批次不同")
    stamp = stamps.pop()
    _require(stamp is None or re.fullmatch(re.escape(report["edit_version"]) +
             r", \d{4}-\d\d-\d\d \d\d:\d\d:\d\d", stamp), "CAM_MIX", "制造包版本或时间格式与本版不符")
    return stamp


def _surface(archive, native, read):
    """The standard-library check supports one top flash per fitted SMD pad."""
    top, paste, vias = Counter(), Counter(), Counter()
    parts = native.pcb.of("COMPONENT")
    for part in read["after"]:
        body = parts[part["id"]]
        sign = 1 if body["angle"] == 0 else -1
        for pad in native.docs[part["fp"]].of("PAD").values():
            pos = tuple(round((body[k] + sign * pad["center" + k.upper()]) * 2540) for k in ("x", "y"))
            top[pos] += 1
            if part["bom"]:
                paste[pos] += 1
    for via in native.pcb.of("VIA").values():
        vias[round(via["centerX"] * 2540), round(via["centerY"] * 2540)] += 1
    for name in (_PTH, _VIA):
        if name in archive.namelist():
            text = archive.read(name).decode("utf-8-sig")
            rows = re.findall(r"(?m)^X(-?\d+\.\d+)Y(-?\d+\.\d+)\r?$", text)
            centers = Counter((round(float(x) * 100000), round(float(y) * 100000)) for x, y in rows)
            _require(centers == vias, "DRILL_MISMATCH", "过孔钻表孔位与板源不符", member=name)
    for name, expected in ((_TOP, top + vias), (_BOTTOM, vias), (_PASTE, paste)):
        if not expected and name not in archive.namelist():
            continue
        text = archive.read(name).decode("utf-8-sig")
        found = Counter((int(x), int(y)) for x, y in re.findall(r"G01X(-?\d+)Y(-?\d+)D03\*", text))
        _require("%FSLAX45Y45*%" in text and "%MOMM*%" in text and found == expected,
                 "CAM_MIX", "顶膏或外铜闪光位置与原生文件和派装清单不符", member=name)


def screen(data, native, report, expected_paste, *, surface=None):
    """Inventory only. Individual drills, copper shapes and apertures belong to inspect."""
    digest = sha256(data).hexdigest()
    try:
        with ZipFile(BytesIO(data)) as archive:
            roles = _plots(archive, expected_paste, report["copper_order"], report)
            holes = report["holes"]
            drills = _drills(archive, holes)
            stamp = _batch(archive, [*roles, *drills], report)
            if surface is not None:
                _surface(archive, native, surface)
            report["cam"] = dict(gerber_sha256=digest, export_stamp=stamp, expected_paste=expected_paste,
                                 drills=drills, zero_holes=holes["total"] == 0,
                                 scope="核对层名、钻表数量和批次。孔槽、实铜与开窗须按 inspect 复核。")
    except (BadZipFile, UnicodeError) as cause:
        raise LayerError("CAM_MIX", "制造包格式或编码异常", file="gerber.zip", file_sha256=digest) from cause
    except LayerError as error:
        if error.issue["code"] == "LAYER_INACTIVE":
            uid = json.dumps(["LAYER", error.issue["layer"]], separators=(",", ":"))
            pcb = native.pcb
            native.locate(error, pcb.numbers.get(uid, pcb.line), pcb, kind="LAYER", id=uid, gerber_sha256=digest)
            raise
        error.report.update(revision=report["revision"], input_sha256=report["sha256"])
        error.locate(file="gerber.zip", file_sha256=digest)
        raise
