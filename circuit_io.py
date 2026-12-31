"""Strict readers for exported pin lists, folder schematics and fitted BOMs."""

from collections import defaultdict
import csv
from dataclasses import dataclass, field
from hashlib import sha256
import io
import json
import math
import re


def need(condition, message="电路输入结构不完整或不支持"):
    if not condition:
        raise ValueError(message)


def _pairs(items):
    result = dict(items)
    need(len(result) == len(items), "电路输入有重复字段")
    return result


def _loads(text):
    return json.loads(text, object_pairs_hook=_pairs, parse_constant=lambda _: need(False))


def _text(value):
    need(isinstance(value, str) and value.strip(), "缺少位号、引脚号或网络名")
    return value.strip()


def _flag(value):
    word = str(value).strip().lower()
    need(word in {"yes", "no", "true", "false", "1", "0", "dnp", "fitted", "是", "否"},
         "无法辨认实装或标记字段")
    return word in {"yes", "true", "1", "是", "fitted"}


def _fitted(row):
    states = [_flag(row[k]) for k in ("EMR_Fitted", "Fitted", "实装", "Populate") if row.get(k) not in ("", None)]
    if row.get("DNP") not in ("", None):
        states.append(str(row["DNP"]).strip().lower() != "dnp" and not _flag(row["DNP"]))
    need(len(set(states)) <= 1, "实装标记相互冲突")
    return states[0] if states else _flag(row.get("Add into BOM", "yes"))


@dataclass
class Pin:
    number: str
    name: str
    net: str
    nc: bool = False


@dataclass
class Part:
    ref: str
    footprint: str
    value: str
    description: str
    fitted: bool
    voltage: str
    pins: list = field(default_factory=list)
    xy: tuple | None = None
    terminal: bool = False
    explicit_dnp: bool = False

    @property
    def nets(self):
        return {p.net for p in self.pins if p.net and not p.nc}


def _part(row):
    def get(*keys):
        value = next((row[k] for k in keys if row.get(k) not in ("", None)), "")
        need(type(value) in (str, int, float), "网表或 BOM 元件字段类型不符")
        return str(value).strip()

    ref = _text(get("Designator", "Ref", "Reference", "位号", "DESIGNATOR")).upper()
    need(re.fullmatch(r"[^\s,;]+", ref), "位号异常")
    value = get("Value", "参数", "值", "Comment")
    desc = " ".join((get("Name", "名称"), value, get("Manufacturer Part", "PARTTYPE", "DeviceName")))
    part = Part(ref, get("FootprintName", "Footprint", "FOOTPRINT", "Package", "封装"),
                value, desc, _fitted(row), get("Voltage", "Rated Voltage", "Voltage Rating", "耐压"))
    # Unpopulated PCB test pads remain electrical terminals. A DNP plug
    # does not. Distinguish them by declared function, not a board ID.
    part.explicit_dnp = row.get("DNP") not in ("", None) and not part.fitted
    bare = (re.search(r"\b(?:pads?|contacts?|probe|test port)\b|测试点|触点", desc, re.I)
            or re.search(r"(?:^|[_-])(?:LANDS?\d*|TEST[A-Z]*\d+)(?:$|[_-])", part.footprint, re.I))
    part.terminal = bool(not part.explicit_dnp and bare and re.match(r"^(?:J|P|TP|CN|X)\d", ref))
    if get("X_mm") or get("Y_mm"):
        part.xy = float(get("X_mm")), float(get("Y_mm"))
        need(all(math.isfinite(x) for x in part.xy), "坐标必须是有限毫米数")
    return part


def _bom(text):
    delimiter = "\t" if "\t" in text.partition("\n")[0] else ","
    rows = csv.DictReader(io.StringIO(text), delimiter=delimiter, strict=True)
    try:
        need(rows.fieldnames and len(set(rows.fieldnames)) == len(rows.fieldnames), "BOM 表头缺少或重复")
        key = next((s for s in ("Designator", "Ref", "Reference", "位号", "DESIGNATOR") if s in rows.fieldnames), None)
        need(key, "BOM 缺少位号列")
        for row in rows:
            need(None not in row and None not in row.values(), "BOM 列数不符")
            refs = re.split(r"[,;，、\s]+", _text(row[key]))
            if row.get("Quantity"):
                need(int(row["Quantity"]) == len(refs), "BOM 数量与位号数不符")
            for ref in refs:
                yield _part({**row, "Designator": ref})
    except csv.Error as exc:
        raise ValueError("BOM 分隔格式错误") from exc


def _pin(number, name, net, attrs):
    need(isinstance(name, str) or name is None or type(name) is int, "引脚名类型错误")
    name, net = ("" if name is None else str(name)).strip(), (net or "").strip()
    nc = bool(re.fullmatch(r"NC|N\.C\.?|NO_CONNECT", name, re.I)
              or re.fullmatch(r"(?:NC|NO_CONNECT)(?:[_-]\d+)?", net, re.I)
              or _flag(attrs.get("NO_CONNECT", "no")))
    return Pin(_text(str(number) if type(number) is int else number), name, net, nc)


def _jlc(data):
    components = data["components"]
    need(isinstance(components, dict))
    for item in components.values():
        part = _part(item["props"])
        pins = item["pinInfoMap"]
        need(isinstance(pins, dict))
        for key, pin in pins.items():
            need("net" in pin and isinstance(pin["net"], str), "引脚缺少 net")
            props = pin.get("props", {})
            part.pins.append(_pin(pin.get("number", key), pin.get("name", props.get("Pin Name")),
                                  pin["net"], {**props, **pin}))
        yield part


def _protel(text):
    lines = [x.strip() for x in text.splitlines() ]
    while lines and not lines[0]:
        lines.pop(0)
    if lines and lines[0].upper().startswith("PROTEL NETLIST"):
        lines.pop(0)
    parts, by_ref, nets = [], {}, set()
    i = 0
    while i < len(lines):
        tag = lines[i]
        if not tag:
            i += 1
            continue
        need(tag in ("[", "("), "无法辨认 Protel2 块")
        end = lines.index("]" if tag == "[" else ")", i + 1)
        block = lines[i+1:end]
        i = end + 1
        need(block)
        if tag == "[":
            if block[-1] == "*":
                block.pop()
                # The editor emits one separator blank before '*'.
                # Retain empty values inside key/value pairs.
                if block and not block[-1]:
                    block.pop()
            need(block)
            if block[0].upper() == "DESIGNATOR":
                need(len(block) % 2 == 0 and all(block[::2]))
                row = _pairs(list(zip(block[::2], block[1::2])))
                need(row.get("DESIGNATOR", row.get("Designator")) == row.get("Designator", row.get("DESIGNATOR")))
            else:
                need(len(block) >= 3)
                row = dict(Designator=block[0], Footprint=block[1], Value=block[2])
            part = _part(row)
            parts.append(part)
            by_ref[part.ref] = part
        else:
            block = [line for line in block if line]
            need(block)
            net = _text(block[0])
            need(net not in nets and len(block) >= 2, "Protel2 网络重复或为空")
            nets.add(net)
            for line in block[1:]:
                words = line.split()
                ref, sep, number = words[0].rpartition("-")
                need(sep and ref.upper() in by_ref, "Protel2 引脚与元件不符")
                label = words[1].rsplit("-", 1)[-1] if len(words) > 1 else ""
                by_ref[ref.upper()].pins.append(_pin(number, label, net, {}))
    return parts


def _docs(text):
    docs = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        raw, payload = line.split("||", 1)
        payload = payload.removesuffix("|")
        head = _loads(raw)
        if not payload:
            need(docs and head["type"] != "DOCHEAD" and head["id"] not in records.get(head["type"], {}))
            continue  # tombstone, not a live record
        data = _loads(payload)
        kind = head["type"]
        if kind == "DOCHEAD":
            key = data["docType"], data["uuid"]
            need(key not in docs)
            records = docs[key] = defaultdict(dict)
        else:
            need(docs and head["id"] not in records[kind])
            records[kind][head["id"]] = data
    return docs


def _attrs(doc):
    groups = defaultdict(dict)
    for a in doc["ATTR"].values():
        group = groups[a["parentId"]]
        need(a["key"] not in group, "原理图属性重复")
        group[a["key"]] = a["value"]
    return groups


def _native(index, path, read):
    sheets = index["profile"]["sheets"]
    files = list((path.parent / "sch").rglob("*.esch2"))
    need(index["format"] == "folder" and len(sheets) == len(files) == 1, "仅支持单页原理图文件夹工程")
    uid = next(iter(sheets))
    docs = _docs(read(files[0], "sheet"))
    need([k[1] for k in docs if k[0] == "SCH_PAGE"] == [uid] and sheets[uid]["uuid"] == uid)
    page = docs["SCH_PAGE", uid]
    need(page["META"]["META"]["schematic"] == sheets[uid]["schematic_uuid"])
    need(page.keys() <= {"META", "CANVAS", "COMPONENT", "ATTR", "WIRE", "LINE", "RECT", "TEXT", "CIRCLE", "ARC"},
         "原理图存在不支持的图元")
    # Every supported wire is explicitly named. Shared endpoints and T joins
    # count as junctions, an interior crossing alone does not.
    attrs = _attrs(page)
    segments = []
    for line in page["LINE"].values():
        group = line["lineGroup"]
        need(group in page["WIRE"], "存在无归属线段")
        net = _text(attrs[group]["NET"])
        x, y, u, v = [line[k] for k in ("startX", "startY", "endX", "endY")]
        need(all(type(n) in (int, float) and math.isfinite(n) for n in (x,y,u,v)))
        segments.append((x, y, u, v, net))
    need(set(page["WIRE"]) == {line["lineGroup"] for line in page["LINE"].values()})

    def at(a, b):
        nets = {net for x,y,u,v,net in segments
                if min(x,u) <= a <= max(x,u) and min(y,v) <= b <= max(y,v)
                and (a-x)*(v-y) == (b-y)*(u-x)}
        need(len(nets) <= 1, "原理图同点有冲突网名")
        return next(iter(nets), "")

    for x,y,u,v,_ in segments:
        at(x,y)
        at(u,v)
    used = set()
    for cid, comp in page["COMPONENT"].items():
        row = attrs[cid]
        symbol = docs["SYMBOL", row["Symbol"]]
        if symbol["META"]["META"].get("docType") == 20 and not symbol["PIN"]:
            need(symbol["META"]["META"]["title"] == "Drawing-Symbol_A4"
                 and not row.get("Designator") and not row.get("Footprint"), "图框属性异常")
            continue
        names = _attrs(symbol)
        if row.get("Device"):
            defaults = docs["DEVICE", row["Device"]]["META"]["META"]["attributes"]
            need(defaults["Symbol"] == row["Symbol"], "器件符号不符")
            row = {**defaults, **{k:v for k,v in row.items() if v is not None}}
        footprint = docs["FOOTPRINT", row["Footprint"]]["META"]["META"]["title"]
        part = _part({**row, "FootprintName": footprint})
        angle = comp.get("rotation", 0)
        need(angle in (0, 90, 180, 270) and not comp.get("isMirror"), "不支持镜像或任意角原理图符号")
        for pid, pin in symbol["PIN"].items():
            if pin["partId"] != comp["partId"]:
                continue
            x, y = pin["x"], pin["y"]
            for _ in range(int(angle // 90)):
                x, y = -y, x
            net = at(comp["x"] + x, comp["y"] + y)
            if net:
                used.add(net)
            p = names[pid]
            part.pins.append(_pin(p["Pin Number"], p.get("Pin Name"), net, p))
        need(part.pins, "符号无可用引脚")
        yield part
    need(used == {s[-1] for s in segments}, "原理图有未对应引脚的网络")


def load(source, bom):
    hashes = {}

    def read(path, key):
        raw = path.read_bytes()
        hashes[key] = sha256(raw).hexdigest()
        if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
            return raw.decode("utf-16")
        try:
            return raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            return raw.decode("gb18030")

    try:
        if source.is_dir():
            indices = [f for f in source.iterdir() if f.is_file() and f.suffix.lower() == ".eprj3"]
            need(len(indices) == 1, "工程目录须恰有一个 .eprj3 索引")
            source, = indices
        text = read(source, "netlist")
        if source.suffix.lower() == ".eprj3":
            fmt, parts = "eprj3", list(_native(_loads(text), source, read))
        elif text.lstrip().startswith("{"):
            fmt, parts = "JLCEDA", list(_jlc(_loads(text)))
        else:
            fmt, parts = "Protel2", _protel(text)
        need(parts and any(p.nets for p in parts), "没有可核网络")
        for part in parts:
            need(len({p.number for p in part.pins}) == len(part.pins), "引脚重复或同时分属多个网络")
        if bom is None:
            need(fmt == "eprj3", "独立网表须提供 --bom")
            return fmt, parts, None, hashes
        rows = list(_bom(read(bom, "bom")))
        need(rows, "BOM 没有数据行")
        return fmt, parts, rows, hashes
    except (LookupError, TypeError, AttributeError) as exc:
        raise ValueError("电路输入缺字段或类型不支持") from exc
