"""Offline assembly reconciliation for a native-v1 folder. Requires no EDA process."""

from __future__ import annotations

import csv
from datetime import datetime
from decimal import Decimal
import hashlib
import io
import json
import math
from pathlib import Path
import re
import stat

from layers import LayerError
from layer_capture import capture, screen


_BOM = ("No.", "Quantity", "Designator", "Manufacturer Part", "Footprint", "Name",
        "Supplier Part", "Add into BOM", "EMR_Fitted", "EMR_Revision")
_GROUPED = ("No.", "Quantity", "Comment", "Designator", "Footprint", "Value",
            "Manufacturer Part", "Manufacturer", "Supplier Part", "Supplier")
_COORDS = ("Mid X", "Mid Y", "Ref X", "Ref Y", "Pad X", "Pad Y")
_PNP = ("Designator", "Device", "Footprint", *_COORDS, "Pins", "Layer", "Rotation",
        "SMD", "Comment", "Value", "Type", "Supplier", "Datasheet")
_HEADERS = {"bom.csv": (_BOM, (*_BOM, "Value")), "default.csv": (_GROUPED,),
            "pnp.csv": (_PNP,), "mil.csv": (_PNP,)}
_EXPORTS = {"JLCEDA": "JLCEDA.net", "Protel2": "Protel2.net", "gerber": "gerber.zip",
            **{Path(name).stem: name for name in _HEADERS}}
_MIL = 0.0254  # mm


class _Mismatch(ValueError):
    """A disagreement within the provided files, reported without host paths."""


def _require(ok, message):
    if not ok:
        raise _Mismatch(message)


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _text(value):
    return isinstance(value, str) and value and value == value.strip() and value.isprintable()


def _input(bom):
    if not isinstance(bom, dict) or not bom or not all(
            _text(ref) and _text(part) for ref, part in bom.items()):
        raise ValueError("需要非空的实装位号和完整料号字符串映射")


def _parse_table(name: str, raw: bytes, report: dict, *, wp=False) -> dict:
    """Check the byte and column contract before indexing any identifiers."""
    info = report["格式"][name] = {"SHA256": _sha(raw), "字节数": len(raw),
                                 "文件头": raw[:2].hex(" ").upper()}
    _require(raw.startswith(b"\xff\xfe"), f"{name} 缺少 UTF-16LE 文件头 FF FE")
    try:
        decoded = raw[2:].decode("utf-16-le", errors="strict")
    except UnicodeError as exc:
        raise _Mismatch(f"{name} 无效的 UTF-16LE") from exc
    _require(not any(c in decoded for c in "\0\ufeff\ufffe\ufffd"), f"{name} 有异常编码标记")
    reader = csv.reader(io.StringIO(decoded, newline=""), delimiter="\t", strict=True)
    rows = {}
    try:
        header = tuple(next(reader, ()))
        schemas = ((*_BOM, "Value", "EMR_CandidateSKU"),) if wp and name == "bom.csv" else _HEADERS[name]
        _require(header in schemas, f"{name} 应按制表符分列，列名或顺序不符")
        info.update({"编码": "UTF-16LE", "分隔": "TAB", "列": list(header)})
        for seq, fields in enumerate(reader, 1):
            label = f"{name} 第 {reader.line_num} 行"
            _require(len(fields) == len(header) and all(x.isprintable() for x in fields),
                     f"{label} 列数不符或有控制字符")
            row = dict(zip(header, fields))
            # Only the grouped BOM's Designator column may contain a list.
            refs = row["Designator"].split(",") if header == _GROUPED else [row["Designator"]]
            if "Quantity" in row:
                _require(row["No."] == str(seq) and row["Quantity"] == str(len(refs)),
                         f"{label} 序号或数量不符")
                _require(_text(row["Manufacturer Part"]), f"{label} 料号缺失或含多余空白")
            if name == "bom.csv":
                _require(row["EMR_Fitted"] == row["Add into BOM"] == "yes"
                         and _text(row["EMR_Revision"]), f"{label} 实装状态或版本不明")
            _require(_text(row["Footprint"]), f"{label} 缺少封装")
            for ref in refs:
                _require(_text(ref) and "," not in ref and ref not in rows,
                         f"{label} 位号不明确或重复")
                rows[ref] = {**row, "行": reader.line_num}
    except csv.Error as exc:
        raise _Mismatch(f"{name} 第 {reader.line_num} 行制表符表格式错误") from exc
    _require(rows, f"{name} 无数据行")
    info.update({"数据行": reader.line_num - 1, "位号数": len(rows)})
    return rows


def _compare_bom(bom, rows, report):
    observed = {ref: row["Manufacturer Part"] for ref, row in rows.items()}
    report["实装"] = observed
    for ref in sorted(bom.keys() | observed.keys()):
        if ref not in observed:
            issue = "导出缺位号"
        elif ref not in bom:
            issue = "导出多位号"
        elif bom[ref] != observed[ref]:
            issue = "完整料号不同"
        else:
            continue
        report["差异"].append({"位号": ref, "问题": issue, "计划": bom.get(ref),
                              "导出": observed.get(ref), "行": rows.get(ref, {}).get("行")})
        report["问题"].append(f"{ref} {issue}")
    _require(not report["差异"], "实装清单不符，已停止后续比对")


def _report():
    return {"判定": "不符", "问题": [], "差异": [], "格式": {}, "实装": {}}


def check_bom(bom: dict, raw: bytes) -> dict:
    """Check a standalone per-designator export. This does not certify a project."""
    _input(bom)
    report = _report()
    try:
        rows = _parse_table("bom.csv", raw, report)
        report["逐行"] = list(rows.values())
        _compare_bom(bom, rows, report)
        report["判定"] = "通过"
    except _Mismatch as exc:
        report["问题"].append(str(exc))
    return report


def _json(source):
    def unique(pairs):
        obj = dict(pairs)
        _require(len(obj) == len(pairs), "JSON 字段重复")
        return obj

    if isinstance(source, bytes):
        source = source.decode("utf-8")
    data = json.loads(source, object_pairs_hook=unique)
    json.dumps(data, allow_nan=False)
    return data


def _index(rows, key):
    _require(isinstance(rows, list) and rows, f"{key} 明细缺失")
    indexed = {row[key]: row for row in rows}
    _require(len(indexed) == len(rows) and all(map(_text, indexed)), f"{key} 无效或重复")
    return indexed


def _files(root: Path):
    # List local files ourselves. Never open paths supplied by an unverified manifest.
    def visit(path):
        info = path.lstat()
        _require(not stat.S_ISLNK(info.st_mode)
                 and not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT,
                 "目录含链接或重解析点")
        if stat.S_ISDIR(info.st_mode):
            for child in path.iterdir():
                yield from visit(child)
        else:
            _require(stat.S_ISREG(info.st_mode), "目录中有非普通文件")
            yield path.relative_to(root).as_posix(), path

    _require((root / "proof.json").is_file(), "缺少 proof.json")
    paths = dict(visit(root))
    raw = paths.pop("proof.json").read_bytes()
    proof = _json(raw)
    _require(proof["schema"] == "native-v1" and _text(proof["case"]) and _text(proof["version"])
             and proof["release"] is False,
             "缺少 native-v1 导出证据、版本或版次")
    expected = proof["files"]
    needed = {*_EXPORTS.values(), "project/project.eprj3", "plan.json", "readback.json",
              "evidence/save.json"}
    _require(paths.keys() == expected.keys() and needed <= paths.keys(), "整组文件与清单不符或缺件")
    files = {name: path.read_bytes() for name, path in paths.items()}
    for name, data in files.items():
        _require(data and _sha(data) == expected[name], f"{name} 为空或 SHA256 不符")
    return files, proof, _sha(raw)


def _same(left, right):
    """Compare JSON including types (booleans must not alias 0 and 1)."""
    return json.dumps(left, sort_keys=True) == json.dumps(right, sort_keys=True)


def _phases(saved, read, *, wp=False):
    before, after = (_index(state["after"], "ref") for state in (saved, read))
    _require(before.keys() == after.keys(), "首存与重开位号不符")
    for ref, original in before.items():
        current = after[ref]
        a = {k: v for k, v in original.items() if k != "position"}
        b = {k: v for k, v in current.items() if k != "position"}
        _require(_same(a, b), f"{ref} 首存与重开实装属性不符")
        layer, x, y, angle = original["position"]
        layer2, x2, y2, angle2 = current["position"]
        # The saved board stores coordinates rounded to 0.0001 mil.
        _require(_number(layer) == _number(layer2) and
                 (_close(angle, angle2, 0) if wp else _number(angle) == _number(angle2))
                 and _close(x, x2, 0.00005) and _close(y, y2, 0.00005),
                 f"{ref} 首存与重开位姿不符")
    for key in ("details", "detail"):
        if wp and key == "detail":
            a, b = (_index(state[key], "id") for state in (saved, read))
            _require(a.keys() == b.keys() and all(
                _same({k: v for k, v in a[uid].items() if k != "rotation"},
                      {k: v for k, v in b[uid].items() if k != "rotation"})
                and _close(a[uid]["rotation"], b[uid]["rotation"], 0) for uid in a),
                "首存与重开逐盘明细不符")
            continue
        _require(_same(saved[key], read[key]), f"首存与重开 {key} 明细不符")


def _options(args, state, label):
    """This export profile omits a pair of pull-ups when the host supplies both."""
    omitted = [p for p in state["after"] if not p["bom"] and p.get("mpn")]
    host = args["hostPullups"]
    issue = f"{label} 实装选择与主控上拉约定不符"
    _require(args["fitted"] is (not omitted), issue)
    if not omitted:
        _require(host is None, issue)
        return
    _require(len(omitted) == 2 and isinstance(host, dict) and len(host) == 2, issue)
    branches = []
    for p in omitted:
        pins = _index(p["padNets"], "padNumber")
        nets = {pin["net"] for pin in pins.values()}
        _require(len(nets) == len(pins) == 2 and all(map(_text, nets)), issue)
        match = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)([kK]?)", p["other"]["Value"])
        _require(match, f"{p['ref']} 上拉标称值格式不明")
        ohms = Decimal(match[1]) * (1000 if match[2] else 1)
        branches.append((nets, ohms))
    common = branches[0][0] & branches[1][0]
    _require(len(common) == 1, issue)
    for nets, ohms in branches:
        signal, = nets - common
        _require(signal in host and _number(host[signal]) > 0 and Decimal(str(host[signal])) == ohms,
                 f"{label} 主控上拉约定不符，{signal} 应为 {ohms} Ω")


def _evidence(files, proof, report, *, wp_issue=None):
    project = {name[8:]: digest for name, digest in proof["files"].items()
               if name.startswith("project/")}
    saved, read = _json(files["evidence/save.json"]), _json(files["readback.json"])
    report["严格检查"] = {}
    times, options = [], []
    for label, state in (("save", saved), ("reopen", read)):
        stage = proof[label]
        _require(stage["operation"] == f"evidence/{label}.js" and stage["operation"] in files
                 and stage["args"] == f"evidence/{label}-args.json", f"{label} 缺少操作记录")
        args = _json(files[stage["args"]])
        if proof["case"] == "AP" and label == "save":
            # attach creates the board group in this call. Its ID must persist
            # into the saved index, reopen arguments and the reopened group.
            _require(args["board"] is None and args["action"] == "attach" and _text(state["board"]["uuid"]),
                     "首存应创建新板组")
            args = dict(args, board=state["board"]["uuid"])
        variables = {"action", "plan", "change"} if wp_issue is None else {"action", "sync"}
        options.append({key: value for key, value in args.items() if key not in variables})
        _require(args["project"] == "project/project.eprj3" and _text(stage["action"])
                 and stage["action"] == args["action"] and stage["version"] == proof["version"]
                 and type(stage["exit"]) is int and stage["exit"] == 0 and stage["closed"] is True
                 and state["ready"] is True and stage["project"] == project,
                 f"{label} 操作、版本、退出、关闭状态或工程摘要不符")
        stamp = datetime.fromisoformat(stage["utc"])
        _require(stamp.tzinfo is not None, f"{label} 操作时间缺少时区")
        times.append(stamp)
        _require(stage["input_project"].keys() == project.keys()
                 and all(re.fullmatch("[0-9a-f]{64}", digest) for digest in stage["input_project"].values()),
                 f"{label} 输入工程摘要缺失或无效")
        for key in ("stable", "settled"):
            _require(state[key]["ok"] is True and state[key]["timeout"] is False,
                     f"{label} {key} 未稳定或超时")
        _require(state.get("variant", state["revision"]) == proof["case"]
                 and state["revision"] == read["revision"], f"{label} 版次不符")
        if "variant" in state:
            _require(args["variant"] == proof["case"] and args["revision"] == state["revision"],
                     f"{label} 操作参数版次不符")
            if wp_issue is None:
                _require(args["schematicIds"] == {s["ref"]: s["id"] for s in state["details"]},
                         f"{label} 元件 ID 与图源不符")
                _options(args, state, label)
            else:
                _require(args["refs"] == sorted(s["ref"] for s in state["details"])
                         and args["plan_sha256"] == state["plan_sha256"] == proof["files"]["plan.json"]
                         and args["action"] == state["action"] and state["mode"] == ("trigger" if proof["case"] in ("AP", "AM", "AD", "AU") else "worklight"),
                         f"{label} 选择位号、设计摘要或动作不符")
        else:
            _require(args["plan_sha256"] == state["plan_sha256"] == proof["files"]["plan.json"],
                     f"{label} 操作参数与设计摘要不符")
            _require(sorted(args["refs"].split(",")) == sorted(p["ref"] for p in state["after"]),
                     f"{label} 选取位号与回读不符")
        for arg, field in (("board", "board"), ("pcb", "active"), ("sch", "info"), ("page", "pageInfo")):
            _require(args[arg] == state[field]["uuid"] == read[field]["uuid"],
                     f"{label} 的 {arg} ID 与原生回读不符")
        pid = state["project"]
        current = state["current"]
        if proof["case"] == "AP" and label == "save":
            _require("parentBoardName" not in current and state["board"]["name"] == "TriggerA",
                     "新建板组前的 PCB 归属不符")
            current = dict(current, parentBoardName=state["board"]["name"])
        _require(_text(pid) and current == state["active"] == state["board"]["pcb"]
                 and state["active"]["parentProjectUuid"] == state["info"]["parentProjectUuid"] == pid
                 and state["tab"] == f"{args['pcb']}@{pid}" and state["pageTab"] == f"{args['page']}@{pid}",
                 f"{label} 活动文档与工程不符")
        if "plan" in args:
            _require(args["plan"] == _json(files["plan.json"]), f"{label} 设计参数不符")
        _require(stage["pcbSaved"] is state["pcbSaved"] is (True if label == "save" else None)
                 and stage["schSaved"] is state["schSaved"], f"{label} 保存状态不符")
        fields = ("schDrc", "schStrict", "drc", "pcbStrict", "ratlines")
        raw = {k: state[k] for k in fields}
        report["严格检查"][label] = raw
        _require(_same(raw, {k: stage[k] for k in fields}),
                 f"{label} 严格检查与原报不符")
        rats = raw["ratlines"]
        if wp_issue is None:
            _require(raw["schStrict"] is True and raw["pcbStrict"] is True
                     and raw["schDrc"] == raw["drc"] == [] and rats["items"] == []
                     and rats["hasMore"] is False and type(rats["total"]) is int and rats["total"] == 0,
                     f"{label} 严格检查或飞线未清零，见原报")
        else:
            from wp_evidence import strict
            strict(label, raw, wp_issue)
    _require(proof["reopen"]["input_project"] == project and times[0] < times[1]
             and proof["reopen"]["action"] == "capture" and saved["files"] == [],
             "重开输入、导出阶段或时序与首存不符")
    _require(_same(*options), "首存与重开操作参数不一致")
    _phases(saved, read, wp=wp_issue is not None)
    if proof["parent"] is not None:
        # Intermediate edits can precede the final save. Lineage is checked separately.
        parent = proof["parent_project"]
        _require(_text(proof["parent"]) and proof["parent"] != proof["case"]
                 and parent.keys() == project.keys()
                 and all(re.fullmatch("[0-9a-f]{64}", digest) for digest in parent.values()),
                 "上版工程摘要缺失或无效")
    else:
        _require(proof["parent_project"] is None, "独立工程的上版信息不明")
    hashes = _index(read["files"], "key")
    _require(hashes.keys() == _EXPORTS.keys(), "原生回读缺导出字段或含未识别导出")
    for key, name in _EXPORTS.items():
        h = hashes[key]
        _require(h["sha256"] == proof["files"][name] and h["size"] == len(files[name])
                 and h["prefix"] == files[name][:8].hex(), f"{name} 与重开实导摘要不符")
    return read


def _drawing_records(raw):
    for line in raw.decode("utf-8").splitlines():
        left, sep, right = line.partition("||")
        _require(sep, "原生记录缺少分隔符")
        body = right.removesuffix("|")
        yield _json(left), _json(body) if body else None


def _pcb_records(native):
    for doc in native.docs.values():
        yield doc.header, doc.data
        yield from doc.objects.values()


def _documents(records):
    """Read assembly fields only after resolving every native PCB layer."""
    docs = {}
    for head, body in records:
        kind = head["type"]
        if kind == "DOCHEAD":
            key = (body["docType"], body["uuid"])
            _require(key not in docs, "原生文档头重复")
            doc = docs[key] = {"parts": {}, "attrs": {}, "pads": {}}
        elif not docs:
            raise _Mismatch("缺少原生文档头")
        elif key[0] in ("PCB", "SCH_PAGE", "SCH", "FOOTPRINT"):
            if kind == "META":
                _require("meta" not in doc, "原生元数据重复")
                doc["meta"] = body
            elif kind == "PAD" and key[0] == "FOOTPRINT":
                pad = body
                _require(pad["num"] not in doc["pads"], "暂不支持同编号多盘")
                doc["pads"][pad["num"]] = pad
            elif kind == "COMPONENT" and key[0] in ("PCB", "SCH_PAGE"):
                _require(head["id"] not in doc["parts"], "元件 ID 重复")
                doc["parts"][head["id"]] = body
            elif kind == "ATTR" and key[0] in ("PCB", "SCH_PAGE"):
                item = body
                values = doc["attrs"].setdefault(item["parentId"], {})
                _require(item["key"] not in values, "原生元件属性重复")
                values[item["key"]] = item["value"]
    return docs


def _project(files, read, report, proof, *, wp=None):
    index = _json(files["project/project.eprj3"])
    _require(index["format"] == "folder" and type(index["pcb_count"]) is int
             and index["pcb_count"] == 1, "仅支持单板文件夹工程")
    profile = index["profile"]
    board = read["board"]["uuid"]
    pcb = read["active"]["uuid"]
    page = read["pageInfo"]["uuid"]
    sch = read["info"]["uuid"]
    ids = {"boards": board, "pcbs": pcb, "sheets": page, "schematics": sch}
    for group, uuid in ids.items():
        _require(_text(uuid) and profile[group].keys() == {uuid}
                 and profile[group][uuid]["uuid"] == uuid, f"工程索引与回读的 {group} 不符")
    _require(profile["pcbs"][pcb]["board"] == profile["schematics"][sch]["board"] == board
             and profile["sheets"][page]["schematic_uuid"] == sch
             and read["active"]["parentProjectUuid"] == read["project"]
             and read["board"]["pcb"]["uuid"] == pcb, "图、页、板从属关系不符")

    def single(suffix, kind, uuid):
        hits = [k for k in files if k.startswith("project/") and k.endswith(suffix)]
        _require(len(hits) == 1, f"需要唯一的 {suffix} 原件")
        if kind == "PCB":
            plan = _json(files["plan.json"])
            native, layers = capture(files, index, proof, plan,
                                     _json(files["evidence/save.json"]), read)
            report["layers"] = layers
            if wp is None:
                _require("geometry" not in plan and layers["holes"]["total"] == layers["holes"]["vias"],
                         "check 只支持顶面无孔贴片盘，贯通盘及混合工艺须用 inspect")
                fitted = {p["ref"] for p in read["after"] if p["bom"]}
                screen(files["gerber.zip"], native, layers, sum(p["ref"] in fitted for p in read["detail"]),
                       surface=read)
            else:
                wp.native_board(native, layers)
            docs = _documents(_pcb_records(native))
        else:
            docs = _documents(_drawing_records(files[hits[0]]))
        _require([key for key in docs if key[0] == kind] == [(kind, uuid)],
                 f"{suffix} 与索引 ID 不符")
        return docs[kind, uuid], docs

    layout, docs = single(".epcb2", "PCB", pcb)
    schematic, _ = single(".ecfg", "SCH", sch)
    sheet, _ = single(".esch2", "SCH_PAGE", page)
    _require(layout["meta"]["board"] == schematic["meta"]["board"] == board
             and sheet["meta"]["schematic"] == sch
             and layout["meta"]["title"] == profile["pcbs"][pcb]["title"]
             and sheet["meta"]["title"] == profile["sheets"][page]["title"],
             "图、页、板的原件及索引不一致")
    report["工程"] = {"工程ID": read["project"], "板ID": pcb, "页ID": page,
                    "索引SHA256": _sha(files["project/project.eprj3"])}
    footprints = {uid: doc for (kind, uid), doc in docs.items() if kind == "FOOTPRINT"}
    return layout, sheet, footprints


def _number(value):
    _require(type(value) in (float, int) and math.isfinite(value), "需要有限数值")
    return value


def _close(value, target, tol):
    return abs(_number(value) - _number(target)) <= tol + 1e-9


def _positions(plan, parts):
    if "sites" in plan and "parts" not in plan:
        sites = plan["sites"]  # mm
    else:
        sites = {}
        _require("sites" not in plan, "设计坐标口径不明")
        for ref, part in _index(plan["parts"], "ref").items():
            x, y, angle = part["pose"]  # µm
            sites[ref] = (_number(x) / 1000, _number(y) / 1000, angle)
            actual = parts[ref]
            _require(part["fit"] is actual["bom"] and part["mpn"] == actual["mpn"]
                     and part["footprint"] == actual["other"]["Footprint"],
                     f"{ref} 设计与重开料号、封装或实装标记不符")
    _require(sites.keys() == parts.keys(), "设计与重开位号不符")
    return sites


def _centres(part, loc, footprint, detail, pose):
    ref = part["ref"]
    layer, x, y, angle = part["position"]
    tx, ty, rotation = pose
    _require(_number(layer) == _number(loc["layerId"]) == 1
             and _number(angle) == _number(loc["angle"]) == _number(rotation)
             and angle in (0, 180), f"{ref} 只支持顶面 0° 或 180° 元件，且旋转角须同版")
    _require(_close(loc["x"], x, 0) and _close(loc["y"], y, 0)
             and _close(x * _MIL, tx, 0.000005) and _close(y * _MIL, ty, 0.000005),
             f"{ref} 板源、回读与设计参考点不符")
    pads = footprint["pads"]
    _require(pads.keys() == detail.keys() == set(part["pads"])
             and len(pads) == len(part["pads"]), f"{ref} 焊盘编号或数量不符")
    centres = {}
    sign = 1 if angle == 0 else -1
    for num, pad in pads.items():
        _require(_number(pad["layerId"]) == _number(detail[num]["layer"]) == 1
                 and pad["hole"] is None and _number(pad["padOffsetX"]) == _number(pad["padOffsetY"]) == 0,
                 f"{ref}.{num} 仅支持无偏移的顶面贴片盘")
        px = x + sign * _number(pad["centerX"])
        py = y + sign * _number(pad["centerY"])
        dx, dy = detail[num]["center"]
        _require(_close(dx, px, 0.05) and _close(dy, py, 0.05), f"{ref}.{num} 回读盘心与原生封装不符")
        centres[num] = (px, py)
    # In these profiles Mid is the centre of the span of pad centres.
    mid = [(max(axis) + min(axis)) / 2 for axis in zip(*centres.values())]
    first = part["other"].get("EMR_BallOne", "1")
    _require(first in centres, f"{ref} 缺少首脚标记")
    return dict(zip(_COORDS, (*mid, x, y, *centres[first])))


def _match(row, expected, where):
    for col, target in expected.items():
        _require(row[col] == target, f"{where} 的 {col} 不符")


def _check_rows(ref, part, attrs, tables, centres, *, wp=None):
    values = {"Footprint": part["other"]["Footprint"], "Value": attrs["Value"],
              "Comment": attrs["Name"], "Supplier": attrs.get("Supplier", "")}
    if part["bom"]:
        mpn = attrs["Manufacturer Part"]
        supplier = attrs.get("Supplier Part", "")
        single = tables["bom.csv"][ref]
        _match(single, {"Manufacturer Part": mpn, "Name": attrs["Name"], "Supplier Part": supplier,
                        "EMR_Revision": attrs["EMR_Revision"], "Footprint": values["Footprint"]},
               f"bom.csv {ref}")
        if "Value" in single:
            _match(single, {"Value": values["Value"]}, f"bom.csv {ref}")
        _match(tables["default.csv"][ref],
               {**values, "Manufacturer Part": mpn, "Supplier Part": supplier,
                "Manufacturer": attrs.get("Manufacturer", "")}, f"default.csv {ref}")

    fields = {**values, "Device": part["device"]["name"], "Pins": str(len(part["pads"])),
              "Layer": "T", "Rotation": str(int(part["position"][3])), "SMD": "Yes",
              "Type": "", "Datasheet": ""}
    if wp is not None:
        fields.update(wp.pnp_fields(ref))
    for name, unit, scale, tolerance in (("pnp.csv", "mm", _MIL, 0.0005), ("mil.csv", "mil", 1, 0.05)):
        row = tables[name][ref]
        where = f"{name} 第 {row['行']} 行 {ref}"
        _match(row, fields, where)
        for col, expected in centres.items():
            value = row[col]
            _require(re.fullmatch(r"-?[0-9]+(?:\.[0-9]+)?" + unit, value),
                     f"{where} 的 {col} 数值或单位不符，需 {unit}")
            target = expected * scale
            _require(_close(float(value[:-len(unit)]), target, tolerance),
                     f"{where} 的 {col} 为 {value}，板源为 {target:.6f}{unit}")


def _assembly(files, read, tables, report, proof, *, wp=None):
    layout, sheet, footprints = _project(files, read, report, proof, wp=wp)
    parts = _index(read["after"], "ref")
    drawing = _index(read["details"], "ref")
    sites = (_positions(_json(files["plan.json"]), parts) if wp is None else
             {ref: p["pose"] for ref, p in wp.parts.items()})
    fitted = {ref for ref, p in parts.items() if p["bom"] is True}
    _require(tables["bom.csv"].keys() == tables["default.csv"].keys() == fitted,
             "逐位 BOM、合并 BOM 与重开实装位号不符")
    _require(tables["pnp.csv"].keys() == tables["mil.csv"].keys() == parts.keys(),
             "mm、mil 全量坐标与重开板上位号不符")
    _require(parts.keys() == drawing.keys()
             and layout["parts"].keys() == {p["id"] for p in parts.values()}
             and len(parts) == len(layout["parts"]), "原生板源与图板回读位号不符")
    sheet_ids = {p["id"] for p in drawing.values()}
    _require(len(sheet_ids) == len(drawing) and sheet_ids <= sheet["parts"].keys(), "图源元件缺失或重复")
    for cid in sheet["parts"].keys() - sheet_ids:
        extra = sheet["attrs"][cid]
        _require(extra["Convert to PCB"] == extra["Add into BOM"] == extra["EMR_Fitted"] == "no",
                 "图源存在未解释的额外元件")

    netlists = (_json(files["JLCEDA.net"]), _json(read["pcbList"]))
    uids = {layout["attrs"][cid]["Unique ID"] for cid in layout["parts"]}
    for net in netlists:
        _require(net["projectId"] == read["project"] and net["components"].keys() == uids
                 and len(uids) == len(parts), "图板网表的工程或元件 ID 不符")
    pads = {ref: [] for ref in parts}
    for pad in read["detail"]:
        pads[pad["ref"]].append(pad)
    for ref, part in parts.items():
        cid, sch = part["id"], drawing[ref]
        attrs = layout["attrs"][cid]
        fp = footprints[part["fp"]]
        name = fp["meta"]["title"]
        flag = "yes" if ref in fitted else "no"
        _require(type(part["bom"]) is bool and sch["bom"] is part["bom"] and sch["pcb"] is True
                 and attrs["Add into BOM"] == attrs["EMR_Fitted"] == flag
                 and part["other"]["EMR_Fitted"] == sch["other"]["EMR_Fitted"] == flag
                 and attrs["Convert to PCB"] == "yes", f"{ref} 实装标记冲突")
        _require(attrs["Designator"] == ref and attrs["Name"] == part["name"]
                 and attrs["Unique ID"] == sch["unique"] and attrs["Device"] == part["device"]["uuid"]
                 and attrs["Footprint"] == sch["fp"]["uuid"] == part["fp"]
                 and name == sch["fp"]["name"] == part["other"]["Footprint"]
                 and attrs["Value"] == part["other"]["Value"] == sch["other"]["Value"]
                 and attrs["EMR_Revision"] == part["other"]["EMR_Revision"] == read["revision"]
                 and attrs.get("Manufacturer Part") == part.get("mpn") == sch.get("mpn"),
                 f"{ref} 图板源与回读的属性不符")
        _match(sheet["attrs"][sch["id"]], attrs, f"图源 {ref}")
        if wp is not None:
            sku = None if ref == "J2" else wp.parts[ref]["sku"]
            _require(attrs.get("EMR_CandidateSKU") == part["other"].get("EMR_CandidateSKU")
                     == sch["other"].get("EMR_CandidateSKU") == sku
                     and (ref not in fitted or tables["bom.csv"][ref]["EMR_CandidateSKU"] == sku)
                     and not attrs.get("Supplier Part"), f"{ref} 候选 SKU 或已绑定供应料号不符")
        for net in netlists:
            component = net["components"][attrs["Unique ID"]]
            props = component["props"]
            _match(props, {**attrs, "DeviceName": part["device"]["name"], "FootprintName": name},
                   f"网表 {ref}")
            if wp is None and "variant" in read and not part["bom"] and part.get("mpn"):
                pins = {pin["padNumber"]: pin["net"] for pin in part["padNets"]}
                _require(pins == {key: pin["net"] for key, pin in component["pinInfoMap"].items()},
                         f"{ref} 上拉支路脚网与网表不符")
        locate = _centres if wp is None else wp.centres
        centres = locate(part, layout["parts"][cid], fp, _index(pads[ref], "number"), sites[ref])
        _check_rows(ref, part, attrs, tables, centres, wp=wp)
    report["坐标"] = tables["pnp.csv"]
    report["排除"] = sorted(parts.keys() - fitted)
    report["派装"] = {ref: tables["pnp.csv"][ref] for ref in sorted(fitted)}
    report["派装说明"] = "仅供诊断的候选子集。总检查或板图判定未通过时无效，不可直接交给机台。"
    report["板上件数"] = len(parts)
    report["实装件数"] = len(fitted)


def verify_wp(files, proof, issue):
    """Verify a closed WP-family capture in memory. files excludes proof.json."""
    from wp_evidence import verify
    return verify(files, proof, issue)


def reconcile_wp(project: Path) -> dict:
    """Check all native observations against the independent WP assembly requirements."""
    return _reconcile(None, project)


def reconcile(bom: dict, project: Path) -> dict:
    """Bind a fitted BOM to a closed native export set and verify assembly coordinates."""
    _input(bom)
    return _reconcile(bom, project)


def _reconcile(bom, project):
    if (not isinstance(project, Path) or project.name != "project.eprj3"
            or project.parent.name != "project" or not project.is_file()):
        raise ValueError("请指定完整导出目录中的 project/project.eprj3")
    report = _report()
    report.update(revision=None, release=False, issues=[])
    try:
        files, proof, digest = _files(project.parent.parent)
        report.update({"CLI版本": proof["version"], "证据SHA256": digest, "文件数": len(files),
                       "revision": proof["case"]})
        from wp_contract import PARENTS
        if proof["case"] in ("AP", "AM", "AD", "AU"):
            from trigger import verify
            _require(bom is not None, "四层案例须提供本版计划")
            from trigger_cost import project_coordinates
            projections = project_coordinates(project.parent.parent.parent, proof["case"], files)
            report.update(verify(files, proof, digest, bom=bom), 实装坐标=projections)
            return report
        if proof["case"] in PARENTS:
            from wp_evidence import verify
            report.update(verify(files, proof, None, bom=bom))
            return report
        _require(bom is not None, "需要 WP 板族的原生证据")
        read = _evidence(files, proof, report)
        report["版次"] = proof["case"]
        tables = {name: _parse_table(name, files[name], report) for name in _HEADERS}
        _compare_bom(bom, tables["bom.csv"], report)
        _assembly(files, read, tables, report, proof)
        report["判定"] = "通过"
    except LayerError as exc:
        if exc.exit_code == 2:
            exc.report["严格检查"] = report.get("严格检查", {})
            raise
        report["问题"].append(str(exc))
        report["issues"].append(exc.issue)
    except _Mismatch as exc:
        report["问题"].append(str(exc))
    except (OSError, ValueError, LookupError, TypeError, AttributeError, OverflowError, RecursionError):
        report["问题"].append("组内原件不可读、字段缺失或格式不受支持")
    return report
