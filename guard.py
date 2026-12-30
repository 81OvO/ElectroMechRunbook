"""对照改版前批准的范围，只读核验单板、单页的原生文件夹工程。"""

from dataclasses import dataclass
from hashlib import sha256
import json
import math
import os
from pathlib import Path, PurePosixPath
import re
import stat

from layers import LayerError, read_native


MIL = 0.0254
ROLES = ("baseline", "current", "candidate", "rollback")
FILE_LIMIT = 16 * 1024 * 1024


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _object(pairs):
    obj = dict(pairs)
    _require(len(obj) == len(pairs), "JSON 含重复键")
    return obj


def _float(value):
    number = float(value)
    _require(math.isfinite(number), "数值必须有限")
    return number


def _load(text):
    return json.loads(text, object_pairs_hook=_object, parse_float=_float, parse_constant=_float)


def _canonical(data):
    # 区分 JSON 布尔值和数字，避免把解锁和类型变化等同处理。
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"), sort_keys=True, allow_nan=False)


def _fields(obj, names):
    _require(isinstance(obj, dict) and set(obj) == set(names.split()), f"应完整填写 {names}")


def _text(x):
    return isinstance(x, str) and x.strip() and x.isprintable()


def _numbers(values, count):
    return (isinstance(values, list) and len(values) == count
            and all(type(v) in (int, float) and abs(v) < 1e7 for v in values))


def _manifest(path):
    _require(path.stat().st_size <= 1024 * 1024, "清单过大")
    cfg = _load(path.read_text(encoding="utf-8-sig"))
    _fields(cfg, "schema baseline current candidate rollback baseline_files candidate_files request")
    _require(cfg["schema"] in ("guard-v1", "guard-wp-v1", "guard-trigger-v1"), "未知 guard 清单")
    roots = {}
    for role in ROLES:
        value = cfg[role]
        _require(_text(value) and not value.startswith("/") and not any(c in value for c in ":\\"),
                 f"{role} 应使用相对路径和正斜杠")
        roots[role] = Path(os.path.abspath(path.parent / value))
    for i, role in enumerate(ROLES[2:], 2):
        path = roots[role]
        for other in ROLES[:i]:
            alias = roots[other]
            _require(path != alias and not (path.is_dir() and alias.is_dir() and path.samefile(alias)),
                     "候选与回退副本须各用独立目录")
    for files in (cfg["baseline_files"], cfg["candidate_files"]):
        _require(isinstance(files, dict) and len(files) == 4 and "project.eprj3" in files and
                 all(_text(k) and _text(v) and re.fullmatch("[a-f0-9]{64}", v)
                     for k, v in files.items()), "需登记工程四个文件及各自的 SHA-256")
    _require(cfg["baseline_files"].keys() == cfg["candidate_files"].keys(), "只支持同名文件增量改版")
    r = cfg["request"]
    if cfg["schema"] == "guard-trigger-v1":
        from trigger_guard import validate
        validate(r)
        return cfg, roots
    if cfg["schema"] == "guard-wp-v1":
        from wp_guard import validate_request
        validate_request(r)
        return cfg, roots
    _fields(r, "ref pin_mark delta_mm edge_mm locked_refs manual_lines manual_text remove add")
    _require(_text(r["ref"]) and _text(r["pin_mark"]) and _numbers(r["delta_mm"], 2)
             and any(r["delta_mm"]) and _numbers([r["edge_mm"]], 1) and r["edge_mm"] >= 0,
             "检查位号、针脚标记、位移和板边净距")
    for field in ("locked_refs", "manual_lines", "manual_text", "remove"):
        items = r[field]
        _require(isinstance(items, list) and all(_text(i) for i in items)
                 and len(set(items)) == len(items), f"请提供无重复项的 {field}")
    _require(isinstance(r["add"], list), "add 应为线段数组")
    for row in r["add"]:
        _require(isinstance(row, list) and len(row) == 7 and _text(row[0]) and type(row[1]) is int
                 and row[1] in (1, 2) and _numbers(row[2:], 5) and row[2] > 0 and row[3:5] != row[5:],
                 "新增段应列出网络、层号、正线宽、起点和终点")
    return cfg, roots


def _plain(path):
    info = path.lstat()
    _require(not stat.S_ISLNK(info.st_mode) and not (
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT), "不读取工程链接或联接")
    return info


def _tree(root):
    """读取普通文件主数据流。拒绝额外目录、链接和不受支持的文件。"""
    for parent in reversed(root.parents):
        _plain(parent)
    _require(stat.S_ISDIR(_plain(root).st_mode), "缺少工程目录")
    files, folders, pending = {}, set(), [root]
    remaining = FILE_LIMIT
    while pending:
        for entry in pending.pop().iterdir():
            info = _plain(entry)
            name = entry.relative_to(root).as_posix()
            if stat.S_ISDIR(info.st_mode):
                folders.add(name)
                _require(len(folders) <= 3, "出现额外工程目录")
                pending.append(entry)
            else:
                _require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "不读取硬链接或特殊文件")
                _require(len(files) < 32 and info.st_size <= remaining, "工程超出大小或文件数限制")
                with entry.open("rb") as f:
                    files[name] = f.read(remaining + 1)
                remaining -= len(files[name])
                _require(remaining >= 0, "文件在读取期间增长")
    _require(folders == {p.as_posix() for k in files for p in PurePosixPath(k).parents if p.parts},
             "存在空目录")
    return files


def _hashes(files):
    return {k: sha256(v).hexdigest() for k, v in sorted(files.items())}


def _digest(index):
    return sha256(_canonical(index).encode("utf-8")).hexdigest()


@dataclass
class _Document:
    header: dict
    data: dict
    objects: dict

    def of(self, kind):
        return {uid: d for uid, (h, d) in self.objects.items() if h["type"] == kind and d is not None}


def _documents(raw, target):
    docs, tickets = {}, set()
    doc = None
    for row in raw.decode("utf-8").removesuffix("|\n").split("|\n"):
        prefix, sep, body = row.partition("||")
        _require(sep and "\n" not in row, "原生记录分隔符错误")
        h, d = _load(prefix), _load(body) if body else None
        _require(isinstance(h, dict) and (isinstance(d, dict) or not body), "原生记录不是对象")
        kind, ticket = h["type"], h["ticket"]
        _require(_text(kind) and type(ticket) is int and ticket > 0 and ticket not in tickets,
                 "原生记录类型或票号错误")
        tickets.add(ticket)
        if kind == "DOCHEAD":
            _fields(h, "type ticket")
            _require(d and re.fullmatch("[a-f0-9]{16}", d["client"]) and
                     _text(d["uuid"]) and d["uuid"] not in docs and
                     d["docType"] in ("SYMBOL", "DEVICE", "FOOTPRINT", target)
                     and (doc is None or doc.data["docType"] != target), "文档身份或顺序错误")
            doc = docs[d["uuid"]] = _Document(h, d, {})
        else:
            _fields(h, "type ticket id")
            uid = h["id"]
            _require(doc and _text(uid) and uid not in doc.objects, "原生对象标识重复或缺失")
            _require(d is not None, "不支持的删除记录")
            if d and "locked" in d:
                _require(type(d["locked"]) is bool, "锁定状态无效")
            doc.objects[uid] = (h, d)
    _require(doc and doc.data["docType"] == target, f"缺少 {target} 文档")
    return doc, docs


def _one(values, name):
    values = list(values)
    _require(len(values) == 1, f"{name} 缺失或不唯一")
    return values[0]


def _native(files, *, wp=None):
    """检查索引、三份文档的身份链，保留全部原生对象供差异核对。"""
    index = _load(files["project.eprj3"].decode("utf-8"))
    _require(index["format"] == "folder" and index["pcb_count"] == 1, "仅支持单板文件夹工程")
    profile = index["profile"]
    board, pcb, sch, page = (_one(profile[k].values(), k) for k in ("boards", "pcbs", "schematics", "sheets"))
    _require(board["uuid"] == pcb["board"] == sch["board"] and sch["uuid"] == page["schematic_uuid"]
             and all(item["uuid"] in profile[key] for item, key in
                     ((board, "boards"), (pcb, "pcbs"), (sch, "schematics"), (page, "sheets"))),
             "工程索引未关联到同一板组")
    directory = "sch/" + sch["name"] + "/"
    ver = pcb["version"]
    models = {}
    used = {board["uuid"]}
    for key, meta, name in (("PCB", pcb, "pcb/" + pcb["title"] + ".epcb2"),
                            ("SCH", sch, directory + sch["name"] + ".ecfg"),
                            ("SCH_PAGE", page, directory + page["title"] + ".esch2")):
        if key == "PCB":
            native = read_native(files[name], pcb["uuid"], metadata=pcb, revision=wp or ver, name=name)
            doc, docs = native.pcb, native.docs
            models["layers"] = native.receipt()
            _require(all(re.fullmatch("[a-f0-9]{16}", d.data["client"]) for d in docs.values()),
                     "原生文档客户端无效")
            if wp is None:
                _require(all(p["layerId"] == 1 and p["hole"] is None
                             for d in docs.values() if d.data["docType"] == "FOOTPRINT"
                             for p in d.of("PAD").values()), "guard 仅支持顶面无孔贴片盘")
        else:
            doc, docs = _documents(files[name], key)
        # 同一库记录可以随图、板各嵌入一次。新线不得再占用其中的标识。
        used.update(docs)
        for section in docs.values():
            used.update(section.objects)
        d = doc.data
        _require(d["uuid"] == meta["uuid"] and d["version"] == meta["version"] == str(d["updateTime"])
                 and type(d["updateTime"]) is int and d["updateTime"] == meta["updateTime"],
                 f"{key} 版本或身份与索引不符")
        m = _one(doc.of("META").values(), key)
        _require(m["title"] == meta.get("title", meta.get("name")) and
                 (m["schematic"] == sch["uuid"] if key == "SCH_PAGE" else m["board"] == board["uuid"]),
                 f"{key} 标题或归属不符")
        models[key] = doc
        if key == "PCB":
            models.update(library={k: v for k, v in docs.items() if v is not doc}, pcb_name=name)
    _require(len(files) == 4 and models["PCB"].objects["CANVAS"][1]["unit"] == "mil",
             "仅支持四文件、mil 坐标的工程")
    return dict(models, index=index, version=ver, used_ids=used)


def _position(d):
    return [round(d[k] * MIL, 5) for k in ("x", "y")]


def _edge(board, part, pads, request):
    """仅处理顶面零度矩形焊盘及轴对齐的矩形板框，不能用包围盒代替异形框。"""
    _require(part["layerId"] == 1 and part["angle"] == 0 and pads, "要求顶面零度接口和有效焊盘")
    oid, outline = _one(((k, p) for k, p in board.of("POLY").items() if p["layerId"] == 11), "板框")
    path = outline["path"]
    _require(len(path) == 11 and path[2] == "L" and _numbers(path[:2] + path[3:], 10), "不支持此板框")
    xs, ys = path[:1] + path[3::2], [path[1]] + path[4::2]
    points = list(zip(xs, ys))
    _require(len(set(xs)) == len(set(ys)) == 2 and len(set(points)) == 4 and points[0] == points[-1]
             and all((a == c) != (b == d) for (a, b), (c, d) in zip(points, points[1:])), "要求闭合矩形板框")
    x0, x1, y0, y1 = [round(v * MIL, 5) for v in (min(xs), max(xs), min(ys), max(ys))]
    gaps = []
    for pad in pads:
        shape = pad["defaultPad"]
        _require(pad["layerId"] == 1 and shape["padType"] == "RECT" and not pad["specialPad"]
                 and not pad["padOffsetX"] and not pad["padOffsetY"] and not pad["padAngle"]
                 and not pad["relativeAngle"] and min(shape["width"], shape["height"]) > 0, "不支持该焊盘形状或旋转")
        x, y = (round((part[k] + pad["center" + k.upper()]) * MIL + shift, 5)
                for k, shift in zip(("x", "y"), request["delta_mm"]))
        w, h = [shape[k] * MIL / 2 for k in ("width", "height")]
        for side, edge, distance, axis, sign in (("left", x0, x-w-x0, 0, 1), ("right", x1, x1-x-w, 0, -1),
                                                ("bottom", y0, y-h-y0, 1, 1), ("top", y1, y1-y-h, 1, -1)):
            gap = round(distance, 5)
            short = round(max(0, request["edge_mm"] - gap), 5)
            correction = [0, 0]
            correction[axis] = sign * short
            gaps.append(dict(pad=request["ref"] + "." + pad["num"], center_mm=[x, y],
                             outline_id=oid, side=side, edge_mm=edge, gap_mm=gap,
                             required_mm=request["edge_mm"], shortfall_mm=short, correction_mm=correction))
    return min(gaps, key=lambda g: g["gap_mm"])


def _mil(value):
    value = round(value, 4)
    return int(value) if value.is_integer() else value


def _line(row):
    net, layer, *values = row
    width, x1, y1, x2, y2 = (_mil(x / MIL) for x in values)
    return dict(partitionId="", groupId=0, netName=net, layerId=layer, startX=x1, startY=y1,
                endX=x2, endY=y2, width=width, locked=False, zIndex=-1)


def _scope(model, r):
    pcb = model["PCB"]
    lines, marks, attrs = pcb.of("LINE"), pcb.of("STRING"), pcb.of("ATTR")
    labels = [a for a in attrs.values() if a["key"] == "Designator"]
    refs = {a["parentId"]: a["value"] for a in labels}
    parts = pcb.of("COMPONENT")
    _require(len(parts) == len(labels) == len(set(refs.values())) and parts.keys() == refs.keys(), "位号缺失或重复")
    locked = sorted(refs[k] for k, v in parts.items() if v["locked"])
    _require(locked == sorted(r["locked_refs"]), "原生锁定件与登记清单不符")
    ref = r["ref"]
    uid = _one((k for k, v in refs.items() if v == ref), "接口")
    label, fp = (_one((k for k, a in attrs.items() if a["key"] == key and a["parentId"] == uid), key)
                 for key in ("Designator", "Footprint"))
    mark = r["pin_mark"]
    _require(mark in marks and mark not in r["manual_text"] and set(r["manual_text"]) <= marks.keys()
             and set(r["manual_lines"]) <= lines.keys() and not set(r["manual_lines"]) & set(r["remove"]),
             "手调保护项缺失或与授权范围冲突")
    footprint = model["library"][attrs[fp]["value"]]
    _require(footprint.data["docType"] == "FOOTPRINT", "接口封装引用无效")
    pads = footprint.of("PAD")
    nets = {pad_id: pcb.objects[_canonical(["PAD_NET", uid, p["num"], pad_id])][1]["padNet"]
            for pad_id, p in pads.items()}
    moved = {uid: ref, label: ref + ".Designator", mark: ref + ".pin_mark"}
    _require(set(r["remove"]) <= lines.keys(), "撤线超出基线")
    for key in list(moved) + r["remove"]:
        obj = pcb.objects[key][1]
        layer = pcb.objects[_canonical(["LAYER", obj["layerId"]])][1]
        _require(obj["locked"] is False and layer["locked"] is False
                 and not obj.get("groupID", obj.get("groupId")) and not obj["partitionId"],
                 f"禁止改动已锁定或已分组的对象 {key}")
    added = [_line(row) for row in r["add"]]
    affected = set()
    for line in [lines[k] for k in r["remove"]] + added:
        net, layer = line["netName"], line["layerId"]
        _require(net in nets.values() and layer == parts[uid]["layerId"] and line["width"] > 0
                 and pcb.objects[_canonical(["LAYER", layer])][1]["locked"] is False
                 and not pcb.objects[_canonical(["NET", net])][1].get("locked"), "布线超出接口相关网络或层")
        affected.add(net)
    return moved, refs, sorted(affected), added, _edge(pcb, parts[uid], pads.values(), r)


def _changed(a, b):
    if a is None or b is None:
        return ["record"]
    return sorted(k for k in a.keys() | b.keys()
                  if k not in a or k not in b or _canonical(a[k]) != _canonical(b[k]))


def _identity(old, new, files, fail):
    a, b = old["PCB"], new["PCB"]
    if (a.header != b.header or int(new["version"]) <= int(old["version"])
            or set(_changed(a.data, b.data)) - {"client", "version", "updateTime"}):
        fail("BOARD_VERSION", "板头身份不一致或候选版号没有前进")
    if new["pcb_name"] != old["pcb_name"]:
        fail("BOARD_FILE", "板文件名改变")
    # 索引只有目标 PCB 的版本和时间可以变化。
    index = _load(_canonical(old["index"]))
    target = index["profile"]["pcbs"][a.data["uuid"]]
    target.update(version=new["version"], updateTime=b.data["updateTime"])
    if _canonical(index) != _canonical(new["index"]):
        fail("INDEX_CHANGED", "索引发生未授权改动")
    for name, data in files["baseline"].items():
        if name.endswith((".esch2", ".ecfg")) and data != files["candidate"].get(name):
            fail("SCHEMATIC_CHANGED", "原理图或配置文件改变", file=name)
    retained = 0
    for key, label in old["SCH_PAGE"].of("ATTR").items():
        after = new["SCH_PAGE"].objects.get(key, (None, None))[1]
        if _canonical(old["SCH_PAGE"].objects[key]) != _canonical(new["SCH_PAGE"].objects.get(key)):
            fail("SCH_TEXT_CHANGED", "原理图属性或文字改变", id=key, key=label["key"], fields=_changed(label, after))
        elif label["key"] in ("Designator", "Value") and label["valueVisible"]:
            retained += 1

    def lib(x):
        return _canonical([(d.header, d.data, list(d.objects.items())) for d in x["library"].values()])

    if lib(old) != lib(new):
        fail("LIBRARY_CHANGED", "内嵌器件、符号或封装发生变化")
    return retained


def _protected(old_pcb, new_pcb, uid):
    before = old_pcb.objects[uid]
    after = new_pcb.objects.get(uid)
    pos = after[1] if after else None
    return dict(id=uid, before_mm=_position(before[1]), actual_mm=_position(pos) if pos else None,
                retained=_canonical(before) == _canonical(after))


def _compare(old, new, files, r, details, summary, fail):
    a, b = old["PCB"], new["PCB"]
    labels = _identity(old, new, files, fail)
    moved, refs, nets, added, gap = _scope(old, r)
    locks = {ref: _protected(a, b, uid) for uid, ref in refs.items() if ref in r["locked_refs"]}
    texts = [_protected(a, b, uid) for uid in r["manual_text"]]
    details.update(versions=[old["version"], new["version"]], edge=gap, affected_nets=nets,
                   locked_refs=sorted(r["locked_refs"]), manual_lines=r["manual_lines"],
                   manual_text=r["manual_text"], request_delta_mm=r["delta_mm"],
                   locked_components=locks, protected_pcb_text=texts)
    summary.update(ref=r["ref"], min_gap_mm=gap["gap_mm"], schematic_text_count=labels,
                   locked_count=sum(v["retained"] for v in locks.values()),
                   manual_text_count=sum(v["retained"] for v in texts))
    if gap["shortfall_mm"] > 0:
        fail("EDGE_CONFLICT", "目标焊盘与板边冲突。请向板内调整后重审，或保留原位置", **gap)
        return

    ids = list(a.objects)
    if list(b.objects)[:len(ids)] != ids:
        fail("RECORD_ORDER", "原记录缺失、换号或乱序")
    removed, kept, shifts = [], [], {}
    for uid, (header, before) in a.objects.items():
        kind = header["type"]
        next_header, after = b.objects.get(uid, (None, None))
        expected = before
        if uid in moved:
            expected = {**before, **{k: _mil(before[k] + shift / MIL)
                                    for k, shift in zip(("x", "y"), r["delta_mm"])}}
            shifts[moved[uid]] = dict(id=uid, before_mm=_position(before), target_mm=_position(expected),
                                     actual_mm=_position(after) if after else None)
        elif uid in r["remove"]:
            expected = None  # 只允许原头部保留、正文置空。
        if header != next_header or _canonical(expected) != _canonical(after):
            if before and before.get("locked"):
                code = "LOCKED_CHANGED"
            elif kind in ("STRING", "ATTR"):
                code = "TEXT_CHANGED"
            elif kind == "LINE":
                code = "LINE_CHANGED"
            elif uid in moved:
                code = "MOVE_CHANGED"
            else:
                code = "OUT_OF_SCOPE"
            fail(code, "对象与授权不符", id=uid, kind=kind, ref=refs.get(uid),
                 fields=_changed(expected, after), header_changed=header != next_header)
        elif kind == "LINE" and before:
            (removed if expected is None else kept).append(uid)

    extra = [(k, h, d) for k, (h, d) in b.objects.items() if k not in a.objects]
    if len(extra) != len(added):
        fail("ADD_COUNT", "新增对象数量与授权不符", expected=len(added), actual=len(extra))
    ticket = max(h["ticket"] for h, _ in a.objects.values())
    for (uid, h, data), expected in zip(extra, added):
        if (h["type"] != "LINE" or uid in old["used_ids"] or not re.fullmatch("[a-f0-9]{16}", uid)
                or h["ticket"] <= ticket or _canonical(data) != _canonical(expected)):
            fail("ADDED_LINE", "新增对象、票号、层、网络、宽度或端点不符", id=uid, fields=_changed(expected, data))
        ticket = h["ticket"]
    details.update(moved=shifts, removed=removed, added=[k for k, _, _ in extra], retained=kept)
    summary.update(retained_lines=len(kept), removed_lines=len(removed), added_objects=len(extra),
                   manual_line_count=len(set(kept) & set(r["manual_lines"])))


def run(path: Path) -> dict:
    """读取清单指定的四个工程及登记摘要。结果只描述文件，绝不改写工程。"""
    cfg, roots = _manifest(Path(path))
    findings, details, summary = [], {}, {}
    files, actual, verified = {}, {}, {}

    def fail(code, message, **data):
        findings.append(dict(code=code, message=message, **data))

    def read(role):
        try:
            return _tree(roots[role])
        except (OSError, ValueError) as exc:
            fail("PROJECT_READ", "不能完整读取工程", role=role,
                 reason=str(exc) if isinstance(exc, ValueError) else type(exc).__name__)
            return {}

    for role in ROLES:
        files[role] = read(role)
        index = actual[role] = _hashes(files[role])
        expected = cfg["candidate_files" if role == "candidate" else "baseline_files"]
        verified[role] = index == expected
        if not verified[role]:
            fail("ORIGINAL_DRIFT" if role == "current" else role.upper() + "_DRIFT",
                 "整目录与登记摘要不符", role=role, files=_changed(expected, index))
    models = {}
    trigger = cfg["schema"] == "guard-trigger-v1"
    wp = cfg["schema"] == "guard-wp-v1"
    for role in ("baseline", "candidate"):
        try:
            case = cfg["request"]["parent" if role == "baseline" else "target"] if wp else None
            if trigger:
                from trigger_guard import model
                models[role] = model(roots[role], files[role],
                                     cfg["request"]["parent" if role == "baseline" else "target"])
            else:
                models[role] = _native(files[role], wp=case)
        except LayerError as exc:
            exc.locate(role=role)
            if exc.exit_code == 2:
                raise
            findings.append(exc.issue)
        except (ValueError, KeyError, TypeError, AttributeError, IndexError, ArithmeticError, RecursionError) as exc:
            fail("NATIVE_SCOPE", "工程内容、身份或授权范围未通过校验", role=role, reason=str(exc))
    if verified["baseline"] and len(models) == 2:
        try:
            if trigger:
                from trigger_guard import compare
                compare(models, cfg["request"], details, summary, fail)
            elif wp:
                from wp_guard import compare, original_delta
                if not verified["current"] and files["current"]:
                    original_delta(models["baseline"], files["current"], cfg["request"]["parent"],
                                   details, fail)
                compare(Path(path), models, roots, cfg, actual, details, summary, fail)
            else:
                _compare(models["baseline"], models["candidate"], files, cfg["request"],
                         details, summary, fail)
        except (ValueError, KeyError, TypeError, AttributeError, IndexError, ArithmeticError, RecursionError) as exc:
            fail("NATIVE_SCOPE", "工程内容、身份或授权范围未通过校验", reason=str(exc))
    for role in ROLES:
        if _hashes(read(role)) != actual[role]:
            verified[role] = False
            fail("CHANGED_DURING_CHECK", "核验期间文件又有变化，请保留各版重新比对", role=role)

    details.update(files=actual, integrity=verified, layers={k: v["layers"] for k, v in models.items()})
    summary.update(original_matches=verified["current"], rollback_verified=verified["rollback"])
    if not verified["current"]:
        action = "保留最新原件，禁止覆盖。先比对用户修改并重新登记基线。"
    elif findings:
        action = "拒绝候选，保留原件和失败副本。"
    else:
        action = "保留原件，候选仅通过本次文件范围核对。"
    action += "回退副本仅供另存复查。" if verified["rollback"] else "回退副本不可靠，停止回退。"
    return dict(status="fail" if findings else "pass", summary=summary, findings=findings, details=details,
                revision={k: v["version"] for k, v in models.items()}, release=False, issues=findings,
                rollback=dict(verified=verified["rollback"], wrote_files=False, action=action,
                              baseline_sha256=_digest(cfg["baseline_files"]),
                              snapshot_sha256=_digest(actual["rollback"]) if actual["rollback"] else None))
