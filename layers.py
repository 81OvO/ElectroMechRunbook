"""Resolve per-record layer provenance in an EasyEDA Pro folder-format PCB.

The input bytes remain the evidence. Only the in-memory view used by existing
readers moves layerId to the body. A DOCHEAD never supplies an object's layer.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from hashlib import sha256
import json
import math
import re


_STANDARD = dict(enumerate((
    "TOP", "BOTTOM", "TOP_SILK", "BOT_SILK", "TOP_SOLDER_MASK", "BOT_SOLDER_MASK",
    "TOP_PASTE_MASK", "BOT_PASTE_MASK", "TOP_ASSEMBLY", "BOT_ASSEMBLY", "OUTLINE",
    "MULTI", "DOCUMENT"), 1))
_KNOWN = {**_STANDARD, **dict.fromkeys(range(15, 47), "SIGNAL"),
          **dict.fromkeys(range(361, 394), "SUBSTRATE")}
_COPPER = {"TOP", "BOTTOM", "SIGNAL"}
_ROLES = {"LINE": _COPPER, "FILL": _COPPER, "COMPONENT": {"TOP", "BOTTOM"},
          "POLY": {"OUTLINE"}, "ATTR": {"TOP_SILK"}, "STRING": {"TOP_SILK"},
          "PAD": {"TOP", "BOTTOM", "MULTI"}}
_ACCEPTED = {
    "PCB": {"CANVAS", "LAYER", "LAYER_PHYS", "PRIMITIVE", "META", "NET", "COMPONENT",
            "ATTR", "PAD_NET", "POLY", "LINE", "VIA", "FILL", "STRING"},
    "FOOTPRINT": {"CANVAS", "LAYER", "PAD", "META"},
}
_VERSION = "4.1.128"
_TRIGGER = {"AP", "AM", "AD", "AU"}
_WP = {"WP", "WPT", "WM", "WD", "WU"}
_VIA_FIELDS = {"partitionId", "groupId", "locked", "netName", "ruleName", "centerX", "centerY",
               "holeDiameter", "viaDiameter", "viaType", "topSolderExpansion", "bottomSolderExpansion",
               "unusedInnerLayers", "propagationDelay"}


class LayerError(ValueError):
    """Evidence failure (1) or malformed typed field (2), with a machine-readable issue."""

    def __init__(self, code, message, *, exit_code=1, **where):
        self.issue = dict(code=code, message=message, **where)
        self.exit_code = exit_code
        self.report = {"检查结果": "错误" if exit_code == 2 else "未通过", "revision": None,
                       "issues": [self.issue], "release": False}
        super().__init__(code, message)

    def locate(self, **where):
        self.issue.update(where)
        self.report["原因"] = str(self)
        return self

    def __str__(self):
        i = self.issue
        location = " ".join(str(i[k]) for k in ("kind", "id", "line") if k in i)
        values = {k: i[k] for k in ("header", "body", "expected", "actual") if k in i}
        detail = json.dumps(values, ensure_ascii=False) if values else ""
        return f"{i['code']} {location} {i['message']} {detail}".strip()


def _demand(ok, code, message, **info):
    if not ok:
        raise LayerError(code, message, **info)


def check_hole_fields(row, *allowed):
    """Don't certify zero holes from a record carrying a second drill description."""
    for key, value in row.items():
        if (key not in allowed and value is not None and
                key.casefold().startswith(("hole", "drill", "slot", "npth", "pth", "cutout"))):
            raise LayerError("HOLE_INVENTORY", f"未支持的独立孔槽字段 {key}")


def _typed(header, body):
    pair = {key: obj["layerId"] for key, obj in (("header", header), ("body", body))
            if "layerId" in obj}
    if any(type(number) is not int for number in pair.values()):
        raise LayerError("LAYER_TYPE", "层号必须为整数", exit_code=2, **pair)
    _demand(len(set(pair.values())) <= 1, "LAYER_CONFLICT", "记录头与正文层号冲突", **pair)
    return pair


def read_layer(doc, kind, id, header, body, layer_table, *, wp=False):
    """Look up a live record against its own {int: LAYER body} table."""
    try:
        section = doc["docType"]
        if "editVersion" in doc:
            _demand(doc["editVersion"] == _VERSION, "NATIVE_VERSION", "未知原生编辑版本")
        locator = wp and section == "FOOTPRINT" and kind == "FILL"
        _demand(locator or kind in _ACCEPTED.get(section, ()) and (kind in _ROLES or kind == "VIA"),
                "LAYER_OBJECT", "对象不在已知层号范围内")
        _demand(isinstance(layer_table, dict) and bool(layer_table) and
                all(type(n) is int and isinstance(v, dict) and n in _KNOWN
                    and v.get("layerType") == _KNOWN[n] and type(v.get("use")) is bool
                    for n, v in layer_table.items()),
                "LAYER_TABLE", "缺少本原生文档的层表")
        pair = _typed(header, body)
        if kind == "VIA":
            _demand(not pair and body.get("viaType") == "NORMAL" and
                    body.get("unusedInnerLayers") == [] and body.keys() <= _VIA_FIELDS,
                    "LAYER_SPAN", "只支持无单层号、全部铜层贯通的普通过孔", **pair)
            span = [n for n in [1, *range(15, 47), 2] if layer_table.get(n, {}).get("use") is True]
            _demand(len(span) >= 2 and span[0] == 1 and span[-1] == 2
                    and all(layer_table[n].get("layerType") == _KNOWN[n] for n in span),
                    "LAYER_TABLE", "无法确定贯通孔铜层范围")
            return dict(layer=None, source="through", span=span)
        _demand(pair, "LAYER_MISSING", "记录头和正文均缺层号")
        number = next(iter(pair.values()))
        layer = layer_table.get(number)
        _demand(layer is not None and layer.get("use") is True,
                "LAYER_INACTIVE", "层号未列入本文件活动层", **pair)
        mark = (wp and section == "PCB" and kind in ("POLY", "FILL") and number == 3
                and body.get("netName") in ("", None))
        if locator:
            _demand(number in (5, 6, 12) and body.get("locked") is True
                    and body.get("netName") == "" and body.get("fillStyle") == "SOLID",
                    "LAYER_ROLE", "WP 封装 FILL 只支持无网的锁定孔和两面阻焊", **pair)
        else:
            _demand(mark or layer["layerType"] in _ROLES[kind], "LAYER_ROLE", "对象与层用途不符", **pair)
        return dict(layer=number, source="both" if len(pair) == 2 else next(iter(pair)))
    except LayerError as error:
        error.locate(kind=kind, id=id, uuid=doc.get("uuid"))
        raise


def _json(text):
    def unique(items):
        result = {}
        for key, value in items:
            _demand(key not in result, "DUPLICATE_KEY", f"重复 JSON 字段 {key}", exit_code=2)
            result[key] = value
        return result

    def finite(value):
        number = float(value)
        _demand(math.isfinite(number), "NATIVE_FORMAT", "原生数值非有限数", exit_code=2)
        return number

    return json.loads(text, object_pairs_hook=unique, parse_float=finite, parse_constant=finite)


def _text(value):
    return isinstance(value, str) and value.strip() and value.isprintable()


@dataclass
class Document:
    header: dict
    data: dict
    line: int
    objects: dict = field(default_factory=dict)
    numbers: dict = field(default_factory=dict)
    layers: dict = field(default_factory=dict)

    def of(self, kind):
        return {uid: d for uid, (h, d) in self.objects.items() if h["type"] == kind and d is not None}


@dataclass
class Native:
    name: str
    digest: str
    revision: str | None
    lines: list
    docs: dict = field(default_factory=dict)
    records: list = field(default_factory=list)

    @property
    def pcb(self):
        return next(d for d in self.docs.values() if d.data["docType"] == "PCB")

    def locate(self, error, line, doc=None, **extra):
        if doc:
            extra.update(uuid=doc.data["uuid"], doc_type=doc.data["docType"],
                         edit_version=doc.data.get("editVersion"), version=doc.data.get("version"))
        error.report.update(revision=self.revision, input_sha256=self.digest)
        return error.locate(file=self.name, file_sha256=self.digest, line=line,
                            raw=self.lines[line-1] if line else None, **extra)

    def receipt(self):
        counts = Counter(r["source"] for r in self.records)
        return dict(file=self.name, sha256=self.digest, uuid=self.pcb.data["uuid"],
                    version=self.pcb.data["version"], edit_version=self.pcb.data["editVersion"],
                    revision=self.revision, counts=dict(counts), synthetic=bool(counts["header"] or counts["both"]),
                    enabled_layers=sorted(k for k, layer in self.pcb.layers.items() if layer["use"]),
                    records=self.records)


def _collect(native, active):
    doc = None
    tickets = set()
    for line, raw in enumerate(native.lines, 1):
        try:
            prefix, sep, payload = raw.partition("||")
            _demand(sep and (payload.endswith("|") or line == len(native.lines) and payload),
                    "NATIVE_FORMAT", "原生记录分隔符缺失", exit_code=2)
            h = _json(prefix)
            _demand(isinstance(h, dict) and _text(h.get("type")), "NATIVE_FORMAT",
                    "原生记录头格式错误", exit_code=2)
            kind, ticket = h["type"], h.get("ticket")
            body = _json(payload.removesuffix("|")) if payload != "|" else None
            _demand(body is None and payload == "|" or isinstance(body, dict),
                    "NATIVE_FORMAT", "原生记录正文格式错误", exit_code=2)
            if kind == "DOCHEAD":
                _demand(set(h) == {"type", "ticket"} and body and _text(body.get("uuid"))
                        and body["uuid"] not in native.docs and
                        body.get("docType") in (*_ACCEPTED, "SYMBOL", "DEVICE"),
                        "NATIVE_DOCUMENT", "原生文档头、UUID 或类型不受支持")
                doc = native.docs[body["uuid"]] = Document(h, body, line)
                if body["docType"] in _ACCEPTED:
                    _demand(body.get("editVersion") == _VERSION and
                            type(body.get("updateTime")) is int and body.get("version") == str(body["updateTime"]),
                            "NATIVE_VERSION", "未知原生编辑版本或文件版次不符")
                if body["docType"] == "PCB":
                    _demand(body["uuid"] == active, "NATIVE_DOCUMENT", "PCB UUID 与活动文档不符")
            else:
                uid = h.get("id")
                _demand(doc and _text(uid) and set(h) - {"layerId"} == {"type", "ticket", "id"},
                        "NATIVE_FORMAT", "原生对象缺少文档、编号或记录头异常", exit_code=2)
                _demand(uid not in doc.objects, "DUPLICATE_ID", "同一文档对象标识重复",
                        kind=kind, id=uid, first_line=doc.numbers.get(uid))
                section = doc.data["docType"]
                if section in _ACCEPTED:
                    _demand(kind in _ACCEPTED[section] or
                            native.revision in _TRIGGER and section == "PCB" and kind in ("POUR", "POURED") or
                            native.revision in _WP and section == "FOOTPRINT" and kind == "FILL", "LAYER_OBJECT",
                            "不支持的原生对象", kind=kind, id=uid)
                else:
                    _demand("layerId" not in h, "LAYER_OBJECT", "库文档记录头不应有板层号", kind=kind, id=uid)
                tombstone = section == "PCB" and (
                    kind == "LINE" or native.revision in _TRIGGER and kind in ("VIA", "STRING") or
                    native.revision in ("WM", "WD", "WU") and kind in ("VIA","FILL"))
                _demand(body is not None or tombstone, "NATIVE_DELETE",
                        "本版 PCB 不支持此类空正文记录", id=uid, kind=kind)
                if body is not None and "locked" in body:
                    _demand(type(body["locked"]) is bool, "NATIVE_FORMAT", "锁定状态无效")
                doc.objects[uid] = h, body
                doc.numbers[uid] = line
            _demand(type(ticket) is int and ticket > 0 and ticket not in tickets,
                    "NATIVE_TICKET", "原生票号重复或无效")
            tickets.add(ticket)
        except LayerError as error:
            native.locate(error, line, doc)
            raise
    _demand(active in native.docs and native.docs[active].data["docType"] == "PCB"
            and doc is native.docs[active], "NATIVE_DOCUMENT", "缺少唯一末尾活动 PCB")


def _table(doc):
    for uid, row in doc.of("LAYER").items():
        key = _json(uid)
        _demand(isinstance(key, list) and len(key) == 2 and key[0] == "LAYER"
                and type(key[1]) is int and key[1] in _KNOWN and key[1] not in doc.layers,
                "LAYER_TABLE", "原生层定义重复或未知", id=uid)
        number = key[1]
        header = doc.objects[uid][0]
        try:
            pair = _typed(header, row)
        except LayerError as error:
            error.locate(kind="LAYER", id=uid)
            raise
        _demand(all(value == number for value in pair.values()) and
                row.get("layerType") == _KNOWN[number] and type(row.get("use")) is bool,
                "LAYER_TABLE", "层表与层 ID、用途或启用标志不符", id=uid)
        doc.layers[number] = row
    _demand(doc.layers, "LAYER_TABLE", "原生文档没有层表")


def _resolve(native, doc):
    try:
        _table(doc)
    except LayerError as error:
        native.locate(error, doc.numbers.get(error.issue.get("id"), doc.line), doc, kind="LAYER")
        raise
    for uid, (h, body) in doc.objects.items():
        kind, line = h["type"], doc.numbers[uid]
        try:
            if body is None:
                # In this format a deletion occupies its own ID, not a later
                # update to another record. It contributes no geometry.
                if "layerId" in h:
                    _typed(h, {})
                info = dict(layer=None, source="deleted")
            elif kind == "POUR":
                pair = _typed(h, body)
                layer = pair.get("body")
                _demand(layer in (15, 16) and doc.layers[layer]["use"] and body["netName"] == "GND"
                        and body["name"] == f"L{layer-13}", "LAYER_ROLE", "四层触发板仅接受两面内层地铜")
                info = dict(layer=layer, source="body")
            elif kind == "POURED":
                tag, parent = _json(uid)
                _demand(tag == kind and parent in doc.of("POUR") and not _typed(h, body)
                        and body["pourFill"], "LAYER_ROLE", "重铺地铜需有原生父图元和有效填充")
                info = dict(layer=doc.of("POUR")[parent]["layerId"], source="parent")
            elif kind in _ROLES or kind == "VIA":
                info = read_layer(doc.data, kind, uid, h, body, doc.layers,
                                  wp=native.revision in _WP)
                if kind == "PAD":
                    check_hole_fields(body, "hole")
                    _demand("hole" in body and (body["hole"] is not None) == (info["layer"] == 12),
                            "LAYER_SPAN", "贴片盘与贯通孔盘的层或孔属性不符")
                    if info["layer"] == 12:
                        hole = body["hole"]
                        _demand(isinstance(hole, dict) and set(hole) == {"holeType", "width", "height"}
                                and hole["holeType"] in ("ROUND", "SLOT")
                                and all(type(hole[k]) in (int, float) and hole[k] > 0 for k in ("width", "height"))
                                and (hole["width"] == hole["height"]) == (hole["holeType"] == "ROUND")
                                and type(body.get("plated")) is bool, "LAYER_SPAN", "未知孔型、孔径或金属化状态")
                    masks = {1: (5,), 2: (6,), 12: (5, 6)}[info["layer"]]
                    for mask in masks:
                        _demand(doc.layers.get(mask, {}).get("use") is True, "LAYER_INACTIVE",
                                "封装焊盘或孔槽要求相应面的阻焊层", layer=mask, role=_KNOWN[mask])
                elif kind == "VIA":
                    check_hole_fields(body, "holeDiameter")
                if info["layer"] is not None:
                    body = dict(body, layerId=info["layer"])
            else:
                _demand(kind == "LAYER" or "layerId" not in h and "layerId" not in body,
                        "LAYER_OBJECT", "对象不应有单层号")
                continue
            doc.objects[uid] = {k: v for k, v in h.items() if k != "layerId"}, body
            native.records.append(dict(uuid=doc.data["uuid"], line=line, kind=kind, id=uid,
                                       raw=native.lines[line-1], **info))
        except LayerError as error:
            native.locate(error, line, doc, kind=kind, id=uid)
            raise
    _demand(all(doc.layers.get(n, {}).get("use") is True for n in (1, 2)),
            "LAYER_TABLE", "缺少双面外铜层")


def read_native(payload, active, *, name="PCB.epcb2", revision=None, metadata=None, cli=None):
    """Validate identity, then normalize live records in PCB and each local footprint."""
    native = Native(name, sha256(payload).hexdigest(), revision,
                    payload.decode("utf-8-sig").splitlines())
    try:
        _collect(native, active)
        pcb = native.pcb
        if metadata is not None:
            _demand(all(metadata.get(k) == pcb.data[k] for k in ("uuid", "version", "updateTime")),
                    "NATIVE_VERSION", "活动 PCB 版本或 UUID 与工程索引不符")
        if cli is not None:
            _demand(re.fullmatch(re.escape(_VERSION) + r"(?:\.[0-9a-f]{8}|\+synthetic)?", cli),
                    "NATIVE_VERSION", "CLI 与原生编辑版本不符")
        for doc in native.docs.values():
            if doc.data["docType"] in _ACCEPTED:
                _resolve(native, doc)
        return native
    except LayerError as error:
        if "file" not in error.issue:
            doc = native.docs.get(active)
            native.locate(error, doc.line if doc else None, doc)
        raise
