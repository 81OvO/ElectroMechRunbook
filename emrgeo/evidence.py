"""Cross-check native drawings, netlists, assembly tables and capture geometry."""
from __future__ import annotations

from collections import Counter, defaultdict
import csv
from io import BytesIO, StringIO
import json
import re
from zipfile import ZipFile


class Mismatch(ValueError):
    """A readable record disagrees with another record."""


def require(condition, where):
    if not condition:
        raise ValueError(where)


def _expect(condition, where):
    if not condition:
        raise Mismatch(where)


def _unique(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, f"重复字段或实体 {key}")
        result[key] = value
    return result


def index(rows, key):
    return _unique((row[key], row) for row in rows)


def loads(data):
    obj = json.loads(data, object_pairs_hook=_unique)
    json.dumps(obj, allow_nan=False)
    return obj


def _fields(row, expected, label):
    for field, target in expected.items():
        _expect(field in row and type(row[field]) is type(target) and row[field] == target,
                f"{label} 的 {field} 不符")


def _project(files, rb):
    _expect(rb["ready"] is True and rb["active"] == rb["current"] == rb["board"]["pcb"]
            and rb["info"] == rb["board"]["schematic"], "重开时的活动文档不符")
    for kind in ("stable", "settled"):
        _fields(rb[kind], {"ok": True, "timeout": False}, kind)
    board, pcb, sch, page = (rb[key] for key in ("board", "active", "info", "pageInfo"))
    _expect(board["name"] == pcb["parentBoardName"] == sch["parentBoardName"] == rb["boardName"]
            and page["parentSchematicUuid"] == sch["uuid"]
            and page["parentSchematicName"] == sch["name"], "回读的图板归属不符")
    _expect(all(obj["parentProjectUuid"] == rb["project"] for obj in (board, pcb, sch))
            and rb["tab"] == pcb["uuid"] + "@" + rb["project"]
            and rb["pageTab"] == page["uuid"] + "@" + rb["project"], "回读会话或页签不符")
    project = loads(files["project/project.eprj3"])
    require(project["format"] == "folder" and project["pcb_count"] == 1, "仅支持单板文件夹工程")
    for key, obj, extra in (
        ("boards", board, {}),
        ("pcbs", pcb, {"board": board["uuid"]}),
        ("schematics", sch, {"board": board["uuid"]}),
        ("sheets", page, {"schematic_uuid": sch["uuid"]}),
    ):
        entries = project["profile"][key]
        _expect(set(entries) == {obj["uuid"]}, f"工程索引 {key} 的 UUID 不符")
        title = "name" if key == "schematics" else "title"
        _fields(entries[obj["uuid"]], {"uuid": obj["uuid"], title: obj["name"], **extra}, key)


def _doc(files, suffix, kind, uid):
    """Read active records only. Other document heads are embedded library entries."""
    (name, data), = [(k, v) for k, v in files.items() if k.startswith("project/") and k.endswith(suffix)]
    rows = defaultdict(dict)
    found = active = False
    for line in data.splitlines():
        encoded, record = line.split(b"||", 1)
        header = json.loads(encoded, object_pairs_hook=_unique)
        tag = header["type"]
        record = record.removesuffix(b"|")
        if tag == "DOCHEAD":
            head = loads(record)
            active = head["docType"] == kind
            if active:
                _expect(not found and head["uuid"] == uid, f"{name} 活动文档 UUID 不符")
                found = True
        elif active and record:
            key = header["id"]
            require(key not in rows[tag], f"{name} 重复 {tag}")
            rows[tag][key] = json.loads(record, object_pairs_hook=_unique)
    require(found and len(rows["META"]) == 1, f"{name} 缺少唯一 {kind} 文档")
    return rows


def _attributes(rows):
    attrs = defaultdict(dict)
    for obj in rows["ATTR"].values():
        group = attrs[obj["parentId"]]
        require(obj["key"] not in group, "原生文档含重复属性")
        group[obj["key"]] = obj["value"]
    return attrs


def _schematic(files, rb, sheet, components):
    sch, page = rb["info"], rb["pageInfo"]
    cfg = _doc(files, ".ecfg", "SCH", sch["uuid"])
    rows = _doc(files, ".esch2", "SCH_PAGE", page["uuid"])
    _fields(cfg["META"]["META"], {"title": sch["name"], "board": rb["board"]["uuid"]}, "原理图")
    _fields(rows["META"]["META"], {"title": page["name"], "schematic": sch["uuid"]}, "原理图页")
    attrs = _attributes(rows)
    items = index([*rb["details"], *rb.get("boundaries", [])], "id")
    _expect(items.keys() == rows["COMPONENT"].keys(), "原理图元件集合不符")
    terminals, ends, isolated = {}, {}, set()
    for uid, item in items.items():
        ref = item["ref"]
        _fields(attrs[uid], {"Designator": ref, "Unique ID": item["unique"],
                             "Symbol": item["sym"]["uuid"], "Footprint": item["fp"]["uuid"]}, ref)
        _expect([rows["COMPONENT"][uid][k] for k in ("x", "y")] == item["position"], f"原图位置 {ref}")
        if item["pcb"] is False:
            net = item["other"]["EMR_Boundary"]
            _fields(attrs[uid], {"EMR_Boundary": net, "Add into BOM": "no", "Convert to PCB": "no"}, ref)
            pin, = item["pins"]
            _expect(net not in ends and item["bom"] is False, f"单端边界 {ref}")
            ends[net] = pin["x"], pin["y"]
            continue
        comp = sheet["components"][item["unique"]]
        nc = {p["terminal"] for p in components[ref]["pads"] if p.get("electrical_net") == ""}
        _fields(comp["props"], {k: v if v is not None else "" for k, v in attrs[uid].items()}, ref)
        for pin in item["pins"]:
            at = pin["x"], pin["y"]
            _expect(at not in terminals and at not in isolated and
                    pin["noConnect"] is (pin["number"] in nc), f"重合或悬空脚 {ref}.{pin['number']}")
            if pin["noConnect"]:
                isolated.add(at)
                continue
            terminals[at] = comp["pinInfoMap"][pin["number"]]["net"]
    wires = index(rb["wires"], "id")
    segments = index(rows["LINE"].values(), "lineGroup")
    _expect(wires.keys() == rows["WIRE"].keys() == segments.keys(), "图上导线集合不符")
    touched = Counter()
    for uid, wire in wires.items():
        coords = [segments[uid][k] for k in ("startX", "startY", "endX", "endY")]
        net = wire["net"]
        _expect(coords == wire["line"] and attrs[uid] == {"NET": net}, f"导线 {uid} 坐标或网络不符")
        a, b = tuple(coords[:2]), tuple(coords[2:])
        if b in terminals:
            a, b = b, a
        _expect(terminals.get(a) == net and b not in terminals and b not in isolated,
                f"脚与原图标网不符 {net}")
        if net in ends:
            _expect(ends[net] == b, f"单端边界位置不符 {net}")
        touched[a] += 1
    _expect(touched == Counter(terminals.keys()), "并非每个原图引脚都对应一根标网导线")
    _expect(set(ends) == {n for n, count in Counter(terminals.values()).items() if count == 1},
            "单端边界集合不符")


def _nets(rb, sheet, components, parts, symbols):
    pcb = loads(rb["pcbList"])
    if "sheetNetlist" in rb:
        _expect(loads(rb["sheetNetlist"]) == sheet, "JLCEDA.net 与原理图回读不符")
    if "parts" in rb:
        _expect(index(rb["parts"], "ref") == parts, "重开的两份元件回读不符")
    ids = {s["unique"] for s in symbols.values()}
    _expect(len(ids) == len(symbols) and components.keys() == parts.keys() == symbols.keys(), "图板位号集合不符")
    nets = {p.get("electrical_net", p["net"]) for c in components.values() for p in c["pads"]} - {""}
    for data in (sheet, pcb):
        _expect(data["projectId"] == rb["project"] and data["components"].keys() == ids,
                "回读工程或网表元件 ID 不符")
        _expect(data["designRule"]["netRule"].keys() == nets, "网表规则的网络集合不符")
    for ref, comp in components.items():
        part, symbol = parts[ref], symbols[ref]
        uid = symbol["unique"]
        fit = "yes" if comp["fit"] else "no"
        attrs = {"Designator": ref, "Unique ID": uid, "Add into BOM": fit, "EMR_Fitted": fit,
                 "EMR_Revision": rb["revision"], "Convert to PCB": "yes", "Device": part["device"]["uuid"],
                 "DeviceName": part["device"]["name"], "Footprint": part["fp"], "FootprintName": comp["package"],
                 "Name": part["name"], "Value": comp["value"]}
        _expect(part["bom"] is symbol["bom"] is comp["fit"] and symbol["pcb"] is True
                and symbol["fp"]["uuid"] == part["fp"] and symbol["fp"]["name"] == comp["package"]
                and symbol.get("mpn") == part.get("mpn") and (not comp["fit"] or part.get("mpn")),
                f"图板封装、料号或实装标志不符 {ref}")
        for obj in (part, symbol):
            _fields(obj["other"], {"Value": comp["value"], "EMR_Revision": rb["revision"],
                                   "EMR_Fitted": fit}, ref)
        pins = index(symbol["pins"], "number")
        pads = index(comp["pads"], "pin")
        logical = {p.get("terminal", k): p.get("electrical_net", p["net"]) for k, p in pads.items()}
        physical = {k: p.get("electrical_net", p["net"]) for k, p in pads.items()}
        _expect(logical.keys() == pins.keys() and Counter(part["pads"]) == Counter(pads.keys())
                and {k: p["net"] for k, p in index(part["padNets"], "padNumber").items()}
                == physical, f"焊盘映射不符 {ref}")
        for data in (sheet, pcb):
            row = data["components"][uid]
            _fields(row["props"], attrs, f"网表 {ref}")
            _expect(row["props"].get("Manufacturer Part") == part.get("mpn"), f"网表料号不符 {ref}")
            expected = logical if data is sheet else physical
            _expect(row["pinInfoMap"].keys() == expected.keys(), f"网表脚号不符 {ref}")
            for num, net in expected.items():
                fields = {"number": num, "net": net}
                if data is sheet:
                    fields["name"] = pins[num]["name"]
                _fields(row["pinInfoMap"][num], fields, f"网表 {ref}.{num}")


def _protel(data, components, parts, symbols):
    lines = data.decode("utf-8-sig").splitlines()
    require(lines[0] == "PROTEL NETLIST 2.0", "不支持的 Protel2.net")
    start, refs = 1, set()
    expected = defaultdict(Counter)
    while start < len(lines) and lines[start] == "[":
        end = lines.index("]", start)
        fields = lines[start + 1:end - 2]
        require(lines[end - 2:end] == ["", "*"] and len(fields) % 2 == 0, "Protel2 元件字段格式错误")
        item = _unique(zip(fields[::2], fields[1::2]))
        ref = item["DESIGNATOR"]
        _expect(ref in components and ref not in refs, f"Protel2 多余或重复位号 {ref}")
        refs.add(ref)
        part, symbol = parts[ref], symbols[ref]
        device = part["device"]["name"]
        fit = "yes" if part["bom"] else "no"
        _fields(item, {"Designator": ref, "PARTTYPE": device, "Device": device, "Unique ID": symbol["unique"],
                       "EMR_Fitted": fit, "Add into BOM": fit, "EMR_Revision": part["other"]["EMR_Revision"],
                       "Value": part["other"]["Value"], "Name": part["name"], "Symbol": symbol["sym"]["name"],
                       "FOOTPRINT": components[ref]["package"]}, f"Protel2 {ref}")
        _expect(item.get("Manufacturer Part") == part.get("mpn"), f"Protel2 料号不符 {ref}")
        pins = index(symbol["pins"], "number")
        logical = {p.get("terminal", p["pin"]): p.get("electrical_net", p["net"])
                   for p in components[ref]["pads"]}
        for pin, net in logical.items():
            if net:
                expected[net][f"{ref}-{pin} {device}-{pins[pin]['name']}"] += 1
        start = end + 1
    _expect(refs == components.keys(), "Protel2 元件集合不符")
    actual = {}
    while start < len(lines):
        require(lines[start] == "(", "Protel2 网络格式错误")
        end = lines.index(")", start)
        name = lines[start + 1].strip()
        require(name not in actual and end > start + 2, "Protel2 重复或空网络")
        # The final column is the electrical type, not part of the pin identity.
        actual[name] = Counter(s.strip().rsplit(None, 1)[0] for s in lines[start + 2:end])
        start = end + 1
    _expect(actual == expected, "Protel2.net 脚号、脚名或网络不符")


_BOM = "No.|Quantity|Designator|Manufacturer Part|Footprint|Name|Supplier Part|Add into BOM|EMR_Fitted|EMR_Revision"
_GROUP = "No.|Quantity|Comment|Designator|Footprint|Value|Manufacturer Part|Manufacturer|Supplier Part|Supplier"
_PNP = ("Designator|Device|Footprint|Mid X|Mid Y|Ref X|Ref Y|Pad X|Pad Y|Pins|Layer|"
        "Rotation|SMD|Comment|Value|Type|Supplier|Datasheet")


def _table(files, name, schemas):
    data = files[name]
    require(data.startswith(b"\xff\xfe"), f"{name} 缺少 UTF-16LE 标记 FF FE")
    text = data[2:].decode("utf-16-le")
    try:
        rows = csv.reader(StringIO(text, newline=""), delimiter="\t", strict=True)
        columns = next(rows, None)
        require(columns in [s.split("|") for s in schemas], f"{name} TSV 表头或字段顺序错误")
        for i, row in enumerate(rows, 2):
            require(len(row) == len(columns), f"{name} 第 {i} 行列数错误")
            yield dict(zip(columns, row))
    except csv.Error as exc:
        raise ValueError(f"{name} TSV 格式错误") from exc


def _bom(files, parts, sheet, symbols):
    fitted = {ref for ref, item in parts.items() if item["bom"]}
    for name, schemas in (("bom.csv", [_BOM, _BOM + "|Value"]), ("default.csv", [_GROUP])):
        seen = []
        for i, row in enumerate(_table(files, name, schemas), 1):
            refs = row["Designator"].split(",")
            _fields(row, {"No.": str(i), "Quantity": str(len(refs))}, name)
            for ref in refs:
                _expect(ref in fitted, f"{name} 多余或不应装配的位号 {ref}")
                props = sheet["components"][symbols[ref]["unique"]]["props"]
                expected = {"Manufacturer Part": parts[ref]["mpn"], "Footprint": props["FootprintName"],
                            "Supplier Part": props.get("Supplier Part", "")}
                if name == "bom.csv":
                    expected.update({"Name": props["Name"], "Quantity": "1", "Add into BOM": "yes",
                                     "EMR_Fitted": "yes", "EMR_Revision": props["EMR_Revision"]})
                else:
                    expected.update(Comment=props["Name"], Manufacturer=props.get("Manufacturer", ""),
                                    Supplier=props.get("Supplier", ""))
                if "Value" in row:
                    expected["Value"] = props["Value"]
                _fields(row, expected, f"{name} {ref}")
            seen.extend(refs)
        _expect(Counter(seen) == Counter(fitted), f"{name} 实装位号遗漏或重复")


def _positions(files, name, unit, factor, tolerance, components, parts, symbols):
    rows = index(_table(files, name, [_PNP]), "Designator")
    _expect(rows.keys() == components.keys(), f"{name} 必须保留全部物理位号")
    worst = 0.0
    for ref, row in rows.items():
        part, comp = parts[ref], components[ref]
        label = f"{name} {ref}"
        pads = index(comp["pads"], "pin")
        _fields(row, {"Device": part["device"]["name"], "Footprint": comp["package"],
                      "Layer": comp["side"], "Pins": str(len(pads)), "SMD": "Yes",
                      "Comment": part["name"], "Value": comp["value"]}, label)
        _expect(re.fullmatch(r"-?\d+(?:\.\d+)?", row["Rotation"]) and
                float(row["Rotation"]) % 360 == comp["angle"] % 360, f"{label} 旋转角度不符")
        first = pads[comp.get("first", symbols[ref]["other"].get("EMR_BallOne", "1"))]
        sizes = ("h", "w") if comp["angle"] % 180 else ("w", "h")
        for axis, size in zip(("x", "y"), sizes):
            lo = min(p[axis] - p[size] / 2 for p in pads.values())
            hi = max(p[axis] + p[size] / 2 for p in pads.values())
            for field, target in (("Mid", (lo + hi) / 2), ("Ref", comp[axis]), ("Pad", first[axis])):
                key = f"{field} {axis.upper()}"
                text = row[key]
                _expect(re.fullmatch(r"-?\d+(?:\.\d+)?" + unit, text), f"{label} {key} 数值或单位不符")
                error = float(text[:-len(unit)]) * factor - target
                _expect(abs(error) <= tolerance + 1e-10,
                        f"{label} {key} 为 {text}，目标 {target:g} mm，偏差 {error:+.7f} mm")
                worst = max(worst, abs(error))
    return round(worst, 9)


def _copper(data, board):
    """Bind this export's top flashes; polygons and drill subtraction belong to metal."""
    with ZipFile(BytesIO(data)) as archive:
        entries = archive.namelist()
        require(len(entries) == len(set(entries)) and all("/" not in n and "\\" not in n for n in entries),
                "gerber.zip 含重复或非平面文件名")
        require(archive.testzip() is None, "gerber.zip 校验错误")
        plot = archive.read("Gerber_TopLayer.GTL").decode("ascii")
    require("%FSLAX45Y45*%" in plot and "%MOMM*%" in plot, "顶铜坐标格式或单位不支持")
    actual = Counter((int(x), int(y)) for x, y in re.findall(r"G01X(-?\d+)Y(-?\d+)D03\*", plot))
    targets = [p for c in board["components"] for p in c["pads"] if 1 in p["layers"]]
    targets += [v for v in board["vias"] if v["lo"] == 1]
    expected = Counter((round(p["x"] * 100000), round(p["y"] * 100000)) for p in targets)
    _expect(actual == expected, "gerber.zip 顶铜焊盘或过孔闪光坐标与本版不符")


def bindings(files, rb, board, issue, *, approval=None):
    """Retain independent findings so one failed table cannot hide the other checks."""
    trigger = board["geometry_check"].get("trigger")
    if trigger or board["geometry_check"].get("worklight"):
        # The intake has already performed the independent standard-library review
        # using exactly these bytes. Never infer a pass from its mere presence.
        require(isinstance(approval, dict), "缺少同版独立对账结果")
        try:
            _copper(files["gerber.zip"], board)
        except Mismatch as exc:
            issue("INTAKE_CAM", str(exc))
        for error in board["geometry_check"].get("conflicts", []):
            issue(error["code"], error["message"], **{k: v for k, v in error.items()
                                                      if k not in {"code", "message"}})
        by_ref = index(board["components"], "ref")
        machine = sorted(k for k, c in by_ref.items() if any(p["paste"] for p in c["pads"]))
        hand = sorted(p["uid"] for c in by_ref.values() for p in c["pads"] if p["process"] == "HAND")
        placed = sorted(approval.get("派装", {}))
        if placed != machine:
            issue("INTAKE_MACHINE", "派装位号与逐盘机贴意图不同", expected=machine, actual=placed)
        return dict(geometry_check=board["geometry_check"], placement=dict(
            raw=sorted(approval.get("坐标", {})), fitted=sorted(approval.get("实装", {})),
            dnp=sorted(k for k, c in by_ref.items() if c["assembly"] == "dnp"),
            contacts=sorted(k for k, c in by_ref.items() if c["assembly"] == "non_bom_feature")
            if trigger else ["J2"], hand=hand, machine=placed,
            machine_verified=placed == machine and approval.get("对账判定") == "通过"))
    components = index(board["components"], "ref")
    parts = index(rb["after"], "ref")
    symbols = index(rb["details"], "ref")
    sheet = loads(files["JLCEDA.net"])
    for code, check, args in (
        ("PROJECT", _project, (files, rb)),
        ("NET", _nets, (rb, sheet, components, parts, symbols)),
        ("SCH", _schematic, (files, rb, sheet, components)),
        ("PROTEL", _protel, (files["Protel2.net"], components, parts, symbols)),
        ("BOM", _bom, (files, parts, sheet, symbols)),
        ("CAM", _copper, (files["gerber.zip"], board)),
    ):
        try:
            check(*args)
        except Mismatch as exc:
            issue("INTAKE_" + code, str(exc))
    errors = {}
    for file, unit, factor, tolerance in (("pnp.csv", "mm", 1, 0.00005), ("mil.csv", "mil", 0.0254, 0.00127)):
        try:
            errors[unit] = _positions(files, file, unit, factor, tolerance, components, parts, symbols)
        except Mismatch as exc:
            issue("INTAKE_PNP", str(exc), file=file)
    placement = {"max_abs_error_mm": errors, "raw": sorted(parts),
                 "fitted": sorted(ref for ref, c in components.items() if c["fit"]),
                 "dnp": sorted(ref for ref, c in components.items() if c["assembly"] == "dnp"),
                 "contacts": sorted(ref for ref, c in components.items()
                                    if c["assembly"] == "non_bom_feature")}
    if board["geometry_check"].get("geometry") == "land-v1":
        machine = sorted(ref for ref, c in components.items() if any(p["paste"] for p in c["pads"]))
        hand = sorted(p["uid"] for c in components.values() for p in c["pads"] if p["process"] == "HAND")
        placement.update(machine=machine, hand=hand, machine_verified=False)
        if "machine.csv" in files:
            rows = index(_table(files, "pnp.csv", [_PNP]), "Designator")
            placed = index(_table(files, "machine.csv", [_PNP]), "Designator")
            if placed != {ref: rows[ref] for ref in machine if ref in rows}:
                issue("INTAKE_MACHINE", "机贴派装表与本版实装位号、全量坐标不符", expected=machine,
                      actual=sorted(placed))
            else:
                placement["machine_verified"] = "mm" in errors
    return {"geometry_check": board["geometry_check"], "placement": placement}

