"""Inspect the approved WP revision chain. Read only ordinary local files.

The manifest pins both snapshots and both route submissions. Logical labels
are resolved through the saved ID map and checked against the live native
records and the independent design contract, including the physical lock bits.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime
from hashlib import sha256
import math
import os
from pathlib import Path
import re

import wp_contract as spec
from exports import _files, _json, _same
from guard import (_canonical, _changed, _fields, _numbers, _one, _plain, _require, _text, MIL)


HAND = "HAND_D3:0"
LOCKS = spec.LOCKED | {"J1_HOLES", "OUTLINE"} | {
    k for k, v in spec.marks("WPT").items() if v["guard"] == "LOCK"}


def _sha(value):
    return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value)


def validate_request(r):
    _fields(r, "parent target parent_proof_sha256 candidate_proof_sha256 manual_lines j2_mm routes")
    _require(r["parent"] in ("WP", "WPT", "WM") and spec.PARENTS.get(r["target"]) == r["parent"],
             "只接受 WP→WPT、WPT→WM 或 WM→WD/WU")
    _require(_sha(r["parent_proof_sha256"]) and _sha(r["candidate_proof_sha256"]),
             "必须锚定两版原生收件凭证")
    _require(_numbers(r["j2_mm"], 2) and isinstance(r["manual_lines"], list)
             and len(r["manual_lines"]) == 1 and _text(r["manual_lines"][0]), "请指定 J2.1 与原生手调段 ID")
    _fields(r["routes"], "before after")
    for source in r["routes"].values():
        _fields(source, "path sha256")
        name = source["path"]
        _require(_text(name) and not name.startswith("/") and not any(c in name for c in ":\\")
                 and _sha(source["sha256"]), "请用相对路径和 SHA-256 指定两份实用路径清单")


def _collision(point, site):
    x, y = point
    a, b, c, d = site["body_mm"]
    # Five 1.60 mm lands on a 2.54 mm pitch over the reserved footprint.
    rect = [x-.8, y-.8, x+10.96, y+.8]
    gap = math.hypot(max(a-rect[2], rect[0]-c, 0), max(b-rect[3], rect[1]-d, 0))
    overlap = max(0,min(rect[2],c)-max(rect[0],a))*max(0,min(rect[3],d)-max(rect[1],b))
    return dict(moving="J2", locked="S1", j2_mm=point, j2_bounds_mm=[round(n, 6) for n in rect],
                lock_bounds_mm=site["body_mm"], gap_mm=round(gap, 7), required_mm=.5,
                shortfall_mm=round(max(.5-gap, 0), 7), overlap_mm2=round(overlap, 7))


def original_delta(baseline, files, case, details, fail):
    from guard import _native
    current = _native(files, wp=case)
    a,b = baseline["PCB"],current["PCB"]
    refs = {row["parentId"]:row["value"] for row in a.of("ATTR").values() if row["key"]=="Designator"}
    changes = []
    for uid in sorted(a.objects.keys() | b.objects.keys()):
        if _same(a.objects.get(uid), b.objects.get(uid)):
            continue
        first,last = (doc.objects.get(uid,(None,None)) for doc in (a,b))
        h = first[0] or last[0]
        data = dict(id=uid,kind=h["type"],fields=_changed(first[1],last[1]))
        if h["type"]=="STRING":
            data.update(expected=(first[1] or {}).get("text"), actual=(last[1] or {}).get("text"),
                        originally_locked=(first[1] or {}).get("locked"))
            fail("ORIGINAL_TEXT", "原件文字与已封父版不符，保留最新编辑", **data)
        elif h["type"]=="COMPONENT" and last[1] and refs.get(uid)=="J2":
            point = [round(last[1][k]*MIL,5) for k in ("x","y")]
            gap = _collision(point,spec.placements(case)["S1"])
            data.update(gap)
            if gap["shortfall_mm"]:
                fail("LOCK_CONFLICT","原件 J2 实际占区与 S1 锁区冲突",**data)
        changes.append(data)
    details["original_delta"] = changes


def _match_mm(a, b):
    return (type(a) in (int, float) and type(b) in (int, float)
            and math.isfinite(a) and math.isfinite(b) and abs(a-b) <= .00000128)


def _xy(actual, expected):
    return len(actual) == len(expected) and all(_match_mm(v*MIL, n) for v, n in zip(actual, expected))


def _path(data):
    _require(len(data) >= 5 and data[2] == "L" and len(data) % 2 == 1, "仅支持折线")
    values = data[:2]+data[3:]
    return [[x, y] for x, y in zip(values[::2], values[1::2])]


def _outline(row, points):
    actual = _path(row["path"])
    _require(len(actual) == len(points) == 5 and actual[0] == actual[-1]
             and _xy(actual[0], [0, 0]) and (all(_xy(a, b) for a, b in zip(actual, points))
             or all(_xy(a, b) for a, b in zip(reversed(actual), points))), "板框形状或起点不符")


def _polygon(row, points):
    path, = row["path"]
    actual = _path(path)
    goal = points if points[0] == points[-1] else [*points, points[0]]
    _require(len(actual) == len(goal) and actual[0] == actual[-1], "底铜边界未闭合或顶点数改变")
    actual = actual[:-1]
    start = _one((i for i, a in enumerate(actual) if _xy(a, goal[0])), "底铜起点")
    _require(any(all(_xy(actual[(start+inc*i) % len(actual)], v) for i, v in enumerate(goal[:-1]))
                 for inc in (1,-1)), "底铜边界或点序不符")


def _routes(route, protected):
    result = {}
    def add(key, **data):
        _require(_text(key) and key not in result, "路径清单的段、孔或铜区标识不唯一")
        result[key] = data
    _fields(route, "wires vias pours")
    for wire in route["wires"]:
        _fields(wire, "id net layer width points")
        points = wire["points"]
        _require(len(points) > 1 and all(_numbers(p, 2) for p in points)
                 and wire["layer"] in (1, 2) and type(wire["layer"]) is int
                 and _text(wire["net"]) and wire["width"] > 0, "无效的审批线段")
        for i,(a,b) in enumerate(zip(points, points[1:])):
            _require(a != b, "审批线段长度为零")
            key = wire["id"] + ":" + str(i)
            add(key, kind="LINE", start=a, end=b, width=wire["width"],
                layer=wire["layer"], net=wire["net"], lock=key in protected)
    for via in route["vias"]:
        _fields(via, "id x y net hole diameter")
        add("VIA/"+via["id"], kind="VIA", lock=False, **{k:v for k,v in via.items() if k != "id"})
    for copper in route["pours"]:
        _fields(copper, "id net layer points clearance")
        points = copper["points"]
        _require(copper["layer"] == 2 and copper["net"] == "GND" and copper["clearance"] == .3
                 and len(points) >= 3 and all(_numbers(p, 2) for p in points), "底地层、网或间距不符")
        add("FILL/"+copper["id"], kind="FILL", lock=False, layer=2, net="GND", clearance=.3,
            points=points if points[0] == points[-1] else [*points, points[0]])
    return result


def _marks(case):
    result = {"OUTLINE": dict(kind="POLY", lock=True, layer=11, points=[[0,0],[58,0],[58,34],[0,34],[0,0]])}
    groups = {"OUTLINE": ["OUTLINE"]}
    for name, row in spec.marks(case).items():
        x0,y0,x1,y1 = row["box_mm"]
        x, y = (x0+x1)/2, (y0+y1)/2
        locked = row["guard"] == "LOCK" and (case != "WP" or row["ref"] not in spec.TRIM)
        shape = row["shape"]
        if shape == "TEXT":
            result[name] = dict(kind="STRING", layer=3, text=row["label"], lock=locked,
                                center=[x,y], height=1., width=.15)
            groups[name] = [name]
        elif shape == "DOT":
            result[name] = dict(kind="FILL", layer=3, net="", lock=locked, circle=[x,y,.25])
            groups[name] = [name]
        else:
            horizontal = [[x0+.075,y],[x1-.075,y]]
            vertical = [[x,y0+.075],[x,y1-.075]]
            if shape == "CROSS":
                segments = [horizontal, vertical]
            elif shape == "RIGHT_ARROW":
                segments = [horizontal, [[x1-.675,y0+.075],horizontal[1]],
                            [[x1-.675,y1-.075],horizontal[1]]]
            else:
                _require(shape == "K_BAR", "未知极性标识")
                segments = [horizontal if x1-x0 > y1-y0 else vertical]
            groups[name] = []
            for i, segment in enumerate(segments):
                key = name+":"+str(i)
                result[key] = dict(kind="POLY", layer=3, net="", lock=locked, points=segment, width=.15)
                groups[name].append(key)
    return result, groups


def _check_object(key, obj, expected):
    head, body = obj
    kind = expected["kind"]
    _require(head["type"] == kind and body and body["locked"] is expected["lock"]
             and body.get("layerId") == expected.get("layer") and not body.get("groupId")
             and not body.get("partitionId") and body.get("netName", "") == expected.get("net", ""),
             f"{key} 类型、原生锁态、层、分组或网络不符")
    if kind == "VIA":
        _require(_xy([body[k] for k in ("centerX","centerY","holeDiameter","viaDiameter")],
                     [expected[k] for k in ("x","y","hole","diameter")])
                 and body["viaType"] == "NORMAL" and body["unusedInnerLayers"] == []
                 and body["topSolderExpansion"] == body["bottomSolderExpansion"] == -20,
                 f"{key} 过孔坐标、孔径、外径或盖油不符")
    elif kind == "LINE":
        _require(_xy([body[k] for k in ("startX","startY","endX","endY","width")],
                     [*expected["start"], *expected["end"],expected["width"]]), f"{key} 线宽或端点不符")
    elif kind == "STRING":
        _require(_xy([body[k] for k in ("x","y","fontSize","strokeWidth")],
                     [*expected["center"],expected["height"],expected["width"]])
                 and body["text"] == expected["text"] and body["origin"] == "CENTER_MIDDLE"
                 and body["fontFamily"] == "default" and body["angle"] == 0 and body["expansion"] == 0
                 and body["reverse"] is body["mirror"] is False and body["bold"] == body["italic"] == 0,
                 f"{key} 文字、字体、位置或方向不符")
    elif kind == "POLY":
        _require(body["polyType"] == "NORMAL", f"{key} 类型不符")
        if key == "OUTLINE":
            _outline(body,expected["points"])
        else:
            points = _path(body["path"])
            _require(len(points) == 2 and _match_mm(body["width"]*MIL, expected["width"])
                     and all(_xy(a,b) for a,b in zip(points,expected["points"])),f"{key} 丝印线不符")
    elif kind == "FILL":
        _require(body["fillStyle"] == "SOLID" and body["width"] == .2 and not body["isBridgingCopper"]
                 and body["networkList"] == [] and not body["preNet"], f"{key} 实心区域参数不符")
        if expected["layer"] == 3:
            circle, = body["path"]
            # The GTO flash contains the diameter and one full 0.2 mil pen stroke.
            _require(circle[0] == "CIRCLE" and _xy([circle[1], circle[2], circle[3]+body["width"]/2],
                                                   expected["circle"]), f"{key} 极性点不符")
        else:
            _polygon(body, expected["points"])
    else:
        raise ValueError("未知的改版对象")


def _same_spec(a,b):
    if isinstance(b,dict):
        return isinstance(a,dict) and a.keys() == b.keys() and all(_same_spec(a[k],v) for k,v in b.items())
    if isinstance(b,list):
        return isinstance(a,list) and len(a) == len(b) and all(_same_spec(x,y) for x,y in zip(a,b))
    return (type(a) in (float,int) and abs(a-b) <= 1e-10) if type(b) in (float,int) else _same(a,b)


def _check_mapping(pcb, case, route, saved, plan, fail):
    protected = [] if case == "WP" else [HAND]
    _require(plan["protected_segments"] == protected and _same_spec(plan["full_route"],route),
             "实用走线或保护段与独立路径清单不一致")
    expected, groups = _marks(case)
    conductors = _routes(route, protected)
    _require(not expected.keys() & conductors.keys(), "标记与布线键冲突")
    expected.update(conductors)
    # inherited_mapping also contains retired parent segments. Only the
    # completed save's mapping is the live set. Check the parent separately.
    mapping = saved["mapping"]
    blanks = Counter(h["type"] for h,b in pcb.objects.values() if b is None)
    allowed = ({} if case=="WP" else {"LINE":6} if case=="WPT" else {"LINE":19,"VIA":1,"FILL":2})
    _require(blanks == allowed, "原生退役图元种类或删除数量不符")
    _require(set(expected) == set(plan["objects"]) == set(mapping), "许可对象与真实 ID 清单不一一对应")
    actual = {uid for (uid,(h,body)) in pcb.objects.items() if body is not None and
              h["type"] in ("POLY","FILL","LINE","VIA","STRING")}
    _require(len(mapping) == len(actual) and set(mapping.values()) == actual, "原生图元缺失、多出或重复映射")
    for key, intent in expected.items():
        uid = mapping[key]
        try:
            _require(_same_spec(plan["objects"][key], intent), f"{key} 计划图元与独立要求不符")
            _check_object(key, pcb.objects[uid], intent)
        except (ValueError,KeyError,IndexError,TypeError) as exc:
            fail("WP_OBJECT", f"{case} {key} 图元不符", id=uid, reason=str(exc))
    return dict(ids=mapping, groups=groups, expected=expected, route=conductors)


def _group_locks(model, read, checked, case, fail):
    pcb = model["PCB"]
    parts = {item["ref"]:item for item in read["after"]}
    groups = {k:[checked["ids"][i] for i in values] for k,values in checked["groups"].items() if k in LOCKS}
    for ref in spec.LOCKED:
        groups[ref] = [parts[ref]["id"]]
    fp = model["library"][parts["J1"]["fp"]]
    groups["J1_HOLES"] = ([uid for uid,p in fp.of("PAD").items() if p["hole"] is not None] +
                           list(fp.of("FILL")))
    _require(len(groups["J1_HOLES"]) == 10, "J1 四槽与两套定位孔、掩膜图元不全")
    _require(set(groups) == LOCKS and len(LOCKS) == 16, "16 项手调和固定锁定对象未全部识别")
    expect = {k for k in LOCKS if (case != "WP" or not any(r in k for r in spec.TRIM))}
    result = {}
    for key, ids in sorted(groups.items()):
        source = fp if key == "J1_HOLES" else pcb
        rows = [source.objects[uid][1] for uid in ids]
        bits = [v["locked"] for v in rows]
        if any(v is not (key in expect) for v in bits):
            fail("LOCK_STATE", f"{case} {key} 的原生锁态与演练范围不符", ids=ids, actual=bits,
                 expected=key in expect)
        result[key] = dict(ids=ids, locked=all(bits), flags=bits,
                           sha256=sha256(_canonical(rows).encode("utf-8")).hexdigest())
    return result


def _sample(path, model, root, case, expected, request, snapshot, fail):
    from wp_evidence import verify
    role = "baseline" if snapshot == "before" else "candidate"
    proof_key = "parent_proof_sha256" if snapshot == "before" else "candidate_proof_sha256"
    files, proof, digest = _files(root.parent)
    _require(root.name == "project" and digest == request[proof_key] and proof["case"] == case
             and proof["save"]["project"] == proof["reopen"]["project"] == expected,
             f"{role} 工程、两阶段证据或批准摘要不一致")
    saved, read, plan = (_json(files[name]) for name in ("evidence/save.json","readback.json","plan.json"))
    report = verify(files, proof, None)
    for issue in report["issues"]:
        fail(issue["code"], f"{case} {issue['message']}", role=role,
             **{k:v for k,v in issue.items() if k not in ("code","message","role")})
    descriptor = request["routes"][snapshot]
    route_file = Path(os.path.abspath(path.parent / descriptor["path"]))
    for parent in reversed(route_file.parents):
        _plain(parent)
    stat = _plain(route_file)
    _require(route_file.is_file() and stat.st_size <= 4*1024*1024 and stat.st_nlink == 1,
             "路径批准清单须为普通文件")
    data = route_file.read_bytes()
    _require(sha256(data).hexdigest() == descriptor["sha256"] == plan["route_sha256"],
             f"{case} 路径版本与审批摘要不符")
    result = _check_mapping(model["PCB"], case, _json(data), saved, plan, fail)
    result.update(locks=_group_locks(model,read,result,case,fail), case=case, read=read, saved=saved, proof=proof,
                  project={k[8:]:v for k,v in files.items() if k.startswith("project/")},
                  inherited=plan["inherited_mapping"],
                  strict=report["严格判定"], accounted=report["对账判定"], routes_sha256=descriptor["sha256"],
                  proof_sha256=digest)
    return result


def _component_map(sample, kind):
    return {c["id"]: c["ref"] for c in sample["read"]["after" if kind == "PCB" else "details"]}


def _authorized(ref, case, kind):
    movable = set()
    if kind == "PCB" and ((case == "WPT" and ref in spec.TRIM) or (case == "WM" and ref == "J2")):
        movable = {"x"}
        if case == "WPT":
            movable.add("locked")
    return movable


def _components(models, old, new, fail):
    case = new["case"]
    for kind in ("PCB","SCH_PAGE"):
        left, right = (models[k][kind] for k in ("baseline","candidate"))
        before, after = _component_map(old,kind), _component_map(new,kind)
        _require(all(after.get(uid)==ref for uid,ref in before.items()), f"{kind} 原位号原生 ID 变化")
        _require({after[k] for k in after.keys()-before.keys()} == (spec.AUX if case=="WM" else set()),
                 f"{kind} 新增器件范围不符")
        for uid, ref in before.items():
            a,b = left.of("COMPONENT")[uid],right.of("COMPONENT")[uid]
            diff = set(_changed(a,b))
            allowed = _authorized(ref,case,kind)
            if case in ("WD","WU") and ref in spec.AUX:
                if kind == "SCH_PAGE":
                    allowed.add("attrs")
                    _require(set(_changed(a["attrs"],b["attrs"])) <= {"FootprintName"},
                             f"{ref} 图源器件的非封装属性改变")
                else:
                    allowed.add("pinSwapInfo")
            if diff - allowed:
                fail("COMPONENT_CHANGED", f"{kind} {ref} 出现未批准改变", id=uid, fields=sorted(diff-allowed))
        # Attribute keys are stable even when the tool assigns fresh tickets.
        def attrs(doc):
            result = {}
            for uid,row in doc.of("ATTR").items():
                if row["parentId"] in before:
                    k = (row["parentId"],row["key"])
                    _require(k not in result,"元件属性重复")
                    result[k] = uid,row
            return result
        x,y = attrs(left), attrs(right)
        for uid,key in sorted(x.keys() | y.keys()):
            ref = before[uid]
            a,b = x.get((uid,key)),y.get((uid,key))
            allowed = _authorized(ref,case,kind)-{"locked"}
            if case in ("WD","WU") and ref in spec.AUX and key in ("Add into BOM","EMR_Fitted","Footprint"):
                allowed.add("value")
            if a is None or b is None or a[0]!=b[0] or set(_changed(a[1],b[1]))-allowed:
                fail("TEXT_CHANGED",f"{kind} {ref} 属性或文字改变", id=uid, key=key)
            elif "x" in allowed and a[1]["x"] != b[1]["x"]:
                delta = .25 if case == "WPT" else 2.54
                if not _match_mm((b[1]["x"]-a[1]["x"])*MIL, delta):
                    fail("ATTR_MOVE",f"{ref} 属性没有跟随器件平移",id=uid,key=key)


def _assembly_records(before, after, ref_ids, footprints, case):
    """Compare raw records, including embedded library entries in both drawing files."""
    pairs = {"Add into BOM", "EMR_Fitted"}
    flags = {(ref,key) for ref in spec.AUX for key in pairs}
    targets = {key for key in spec.pads("WD") if key.split(".")[0] in spec.AUX} if case=="WD" else set()
    changes = []
    doc = None
    for line, (a,b) in enumerate(zip(before.splitlines(keepends=True), after.splitlines(keepends=True),
                                     strict=True), 1):
        if a.startswith(b'{"type":"DOCHEAD"'):
            doc = _json(a.partition(b"||")[2].rstrip().removesuffix(b"|"))["uuid"]
        if a == b:
            continue
        head,_,x = a.partition(b"||")
        head2,_,y = b.partition(b"||")
        _require(head==head2 and a.endswith(b"|\n") and b.endswith(b"|\n"), "装配改版不能改记录头或分隔符")
        h = _json(head)
        first,last = (_json(row.rstrip().removesuffix(b"|")) for row in (x,y))
        if h["type"]=="ATTR":
            ref = ref_ids.get(first["parentId"])
            key = (ref,first["key"])
            _require(key in flags and first["value"]=="yes" and last["value"]=="no"
                     and _changed(first,last)==["value"]
                     and y == x.replace(b'"value":"yes"', b'"value":"no"', 1),
                     f"第 {line} 行超出撤装许可")
            flags.remove(key)
            changes.append(dict(id=h["id"],line=line,ref=ref,key=first["key"],before="yes",after="no"))
        elif h["type"]=="PAD":
            ref = footprints.get(doc)
            key = f"{ref}.{first['num']}"
            fields = ["bottomPasteExpansion","topPasteExpansion"]
            limit = -23 if ref=="Q2" else -19
            expected = x
            for field in fields:
                token = f'"{field}":'.encode("ascii")
                expected = expected.replace(token+b'0', token+str(limit).encode("ascii"), 1)
            _require(key in targets and _changed(first,last)==fields
                     and all(type(first[k]) in (int,float) and first[k]==0 and last[k]==limit for k in fields)
                     and y == expected,
                     f"第 {line} 行 {key} 仅许可本实例的精确禁膏扩展量")
            targets.remove(key)
            changes.append(dict(id=h["id"],line=line,pad=key,footprint=doc,fields=fields,
                                before_mil=[first[k] for k in fields],after_mil=[last[k] for k in fields]))
        else:
            raise ValueError(f"第 {line} 行发生非装配记录变化")
    _require(not flags and not targets, "装配标志或七盘禁膏差异不全")
    return changes


def _assembly_only(old,new,left,right):
    """No edit clock advanced on these two archived assembly-only branches."""
    p = new["proof"]
    step = p["save"]
    _require(old["case"]=="WM" and new["case"] in ("WD","WU") and not new["saved"]["touched"]
             and step["action"] == "save" and step["source_project"] == p["parent_project"]
             and p["pre_save"] == [dict(action="d" if new["case"]=="WD" else "u",project=step["input_project"])]
             and step["input_project"] == step["project"] == p["reopen"]["input_project"] == p["reopen"]["project"]
             and step["source_project"] != step["input_project"], "装配专用副本、预处理和两阶段证据不闭合")
    _require(_same(left["index"],right["index"]) and left["version"] == right["version"],
             "仅限装配副本且图板索引与原生版本均原样保留")
    changed = {k for k,v in step["source_project"].items() if v!=step["project"][k]}
    _require(len(changed)==2 and {Path(k).suffix for k in changed}=={".epcb2",".esch2"},
             "装配改版只允许图页与 PCB 两份文件发生差异")
    full = old["read"]["after"]
    fp = {p["fp"]:p["ref"] for p in full if p["ref"] in spec.AUX}
    _require(len(fp)==3 and sum(p["fp"] in fp for p in full)==3, "三个撤装件必须分别使用独占的本地封装")
    result = {}
    for path in sorted(changed):
        kind = "PCB" if path.endswith(".epcb2") else "SCH_PAGE"
        result[kind] = _assembly_records(old["project"][path],new["project"][path],
                                         _component_map(old,kind),fp,new["case"])
    return result


def _version(a,b,case):
    if case in ("WD","WU"):
        _require(a==b, "装配分支应保留原生编辑版本，另核图板逐行差异")
    else:
        _require(int(b)>int(a), "板版本未前进")



def _parent_chain(old, new, actual):
    _require(spec.PARENTS[new["case"]] == new["parent"] == old["case"]
             and new["parent_project"] == actual == old["save"]["project"] == old["reopen"]["project"]
             and new["save"]["source_project"] == actual,
             "候选凭证中的父版未锚定到原件")
    times = [datetime.fromisoformat(stage["utc"]) for step in (old,new)
             for stage in (step["save"],step["reopen"])]
    _require(all(t.tzinfo is not None for t in times) and all(a<b for a,b in zip(times,times[1:])),
             "父版与子版首存、重开时序不符")


def _lineage(models, old, new, actual, fail):
    left,right = models["baseline"],models["candidate"]
    _parent_chain(old["proof"], new["proof"], actual["baseline"])
    _require(_same(new["inherited"],old["ids"]), "父版实体 ID 与候选继承清单不符")
    before_deleted = {uid for uid,(h,b) in left["PCB"].objects.items() if b is None}
    after_deleted = {uid for uid,(h,b) in right["PCB"].objects.items() if b is None}
    matching = old["ids"].keys() & new["ids"].keys()
    replaced = {key for key in matching if old["ids"][key] != new["ids"][key]}
    expected = ({k for k in matching if k in old["route"] and k in new["route"]
                 and not _same_spec(old["route"][k],new["route"][k])} if new["case"]=="WM" else set())
    _require(replaced == expected, "原生 ID 替换范围与获准路径不符")
    retired = {old["ids"][key] for key in (old["ids"].keys()-new["ids"].keys()) | replaced}
    _require(after_deleted == before_deleted | retired, "删除占位与退役段不符")
    for uid in after_deleted:
        _require(left["PCB"].objects[uid][0] == right["PCB"].objects[uid][0],
                 f"{uid} 删除记录的原生标识或票号不符")
    for key in sorted((new["ids"].keys()-old["ids"].keys()) | replaced):
        if new["ids"][key] in left["used_ids"]:
            fail("OBJECT_ID", f"{key} 新增对象占用原生标识", actual=new["ids"][key])
    for pre, prior in (("linesBefore","lines"),("outlineBefore","outline"),
                       ("notesBefore","notes"),("fillsBefore","copper"),("viasBefore","vias")):
        rows = old["read"][prior]
        if prior=="vias":
            rows = [dict(v,expansion=old["read"]["viaExpansion"][v["id"]]) for v in rows]
        clicked = new["saved"][pre]
        _require(len(rows)==len(clicked) and
                 _same({row["id"]:row for row in rows}, {row["id"]:row for row in clicked}),
                 f"{pre} 改动前对象与父版重开不符")
    for kind in ("PCB","SCH_PAGE","SCH"):
        a,b = left[kind],right[kind]
        _require(not set(_changed(a.data,b.data))-{"version","client","updateTime"}
                 and a.data["updateTime"] <= b.data["updateTime"], f"{kind} 身份或时间倒退")
    _version(left["version"], right["version"],new["case"])
    if new["case"] in ("WD","WU"):
        return _assembly_only(old,new,left,right)
    index = _json(_canonical(left["index"]))
    for group in ("pcbs","sheets","schematics"):
        entry = _one(index["profile"][group].values(),group)
        for field in ("version","updateTime"):
            entry[field] = right["index"]["profile"][group][entry["uuid"]][field]
    _require(_same(index,right["index"]),"除图板版本外，工程索引发生改变")
    _require(_same(left["SCH"].objects,right["SCH"].objects),"工程原理图配置改变")
    _components(models,old,new,fail)
    for kind in ("LAYER","LAYER_PHYS","CANVAS","META","PRIMITIVE"):
        if not _same(left["PCB"].of(kind),right["PCB"].of(kind)):
            fail("PROJECT_SCOPE",f"{kind} 原生配置超范围改变")
    u1 = _one((s for s in old["read"]["details"] if s["ref"] == "U1"), "U1")["sym"]["uuid"]
    for uid, doc in left["library"].items():
        if uid not in right["library"]:
            fail("LIBRARY_CHANGED", "旧内嵌库被删除", id=uid)
            continue
        after = right["library"][uid]
        approved = doc.objects
        if new["case"] == "WM" and uid == u1:
            _require(doc.data["docType"]=="SYMBOL", "U1 原生符号缺失")
            attrs = doc.of("ATTR")
            pin = _one((a["parentId"] for a in attrs.values()
                        if a["key"]=="Pin Number" and a["value"]=="8"),"U1.8")
            fields = {a["key"]:a["value"] for a in attrs.values() if a["parentId"]==pin}
            _require(pin in doc.of("PIN") and fields["Pin Name"]=="PA1_ADC1" and fields["NO_CONNECT"]=="yes",
                     "只准将 U1.8 的 NC 改接 AUX")
            remove = _one((i for i,a in attrs.items() if a["parentId"]==pin and a["key"]=="NO_CONNECT"),
                          "U1.8 原 NC 标识")
            approved = {k:v for k,v in doc.objects.items() if k!=remove}
        if not _same(approved,after.objects) or not _same(doc.data,after.data):
            fail("LIBRARY_CHANGED", "旧内嵌库发生改变", id=uid)
    new_parts = [p for p in new["read"]["after"] if p["ref"] in spec.AUX]
    new_symbols = [p for p in new["read"]["details"] if p["ref"] in spec.AUX]
    expected_libraries = ({p["fp"] for p in new_parts} | {p["device"]["uuid"] for p in new_parts}
                          | {p["sym"]["uuid"] for p in new_symbols}) if new["case"]=="WM" else set()
    _require(right["library"].keys()-left["library"].keys() == expected_libraries, "出现非预期新增内嵌库")


def _route_changes(before, after, models, fail):
    a,b = before["route"],after["route"]
    retained, removed, added, replaced = [], [], [], []
    for key in sorted(a.keys() | b.keys()):
        if key in a and key in b and _same_spec(a[key],b[key]):
            first,second=before["ids"][key],after["ids"][key]
            old,new=(models[k]["PCB"] for k in ("baseline","candidate"))
            if first != second or not _same(old.objects[first][1],new.objects[second][1]):
                fail("LINE_CHANGED","未授权线、孔或铜区被改号或重写",key=key, before=first, actual=second)
            else:
                retained.append(key)
            continue
        allowed = (after["case"]=="WPT" and key.startswith("HAND_") or
                   after["case"]=="WM" and key.removeprefix("VIA/").startswith(("PROBE_","SENSE2_")) or
                   after["case"]=="WM" and key.startswith("FILL/GND_"))
        if not allowed:
            fail("ROUTE_SCOPE", "走线改动超出许可区域", key=key)
        if key not in a:
            added.append(key)
        elif key not in b:
            removed.append(key)
        else:
            replaced.append(key)
    return dict(retained=retained,removed=removed,added=added,replaced=replaced)


def compare(path, models, roots, cfg, actual, details, summary, fail):
    request = cfg["request"]
    source,target = request["parent"],request["target"]
    gap = _collision(request["j2_mm"],spec.placements(source)["S1"])
    details["clearance"] = gap
    if gap["shortfall_mm"]:
        fail("LOCK_CONFLICT","J2 目标与 S1 锁区冲突。保留原件并核定新位置。",**gap)
    target_xy = spec.placements(target)["J2"]["pose"][:2]
    if request["j2_mm"] != target_xy:
        fail("MOVE_CHANGED","J2 目标与授权位置不符", expected=target_xy, actual=request["j2_mm"])
    old,new = (_sample(path,models[role],roots[role],case,actual[role],request,snapshot,fail)
               for role,case,snapshot in (("baseline",source,"before"),("candidate",target,"after")))
    details["chain"] = [{k:row[k] for k in ("case","strict","accounted","routes_sha256","proof_sha256")}
                        for row in (old,new)]
    details["lock_groups"] = {}
    for key in sorted(LOCKS):
        a,b = old["locks"][key],new["locks"][key]
        retained = a["ids"] == b["ids"] and a["sha256"] == b["sha256"]
        details["lock_groups"][key] = dict(before=a,after=b,retained=retained)
        if not retained and (a["locked"] or target != "WPT"):
            fail("LOCKED_CHANGED", f"{key} 锁定对象改变",before=a,after=b)
    summary.update(locked_count=sum(x["locked"] for x in new["locks"].values()),
                   retained_locks=sum(x["retained"] for x in details["lock_groups"].values()))
    _require(summary["locked_count"]==16, "16 项终值锁定不全")
    hand = []
    for sample,role in ((old,"baseline"),(new,"candidate")):
        uid = sample["ids"][HAND]
        row = models[role]["PCB"].of("LINE")[uid]
        hand.append(dict(key=HAND,id=uid,actual_mil=row,expected_mm=sample["route"][HAND]))
    details["hand"] = hand
    valid = (request["manual_lines"] == [hand[1]["id"]] == [hand[0]["id"]]
             and hand[1]["actual_mil"]["locked"] is True
             and ((hand[0]["actual_mil"]["locked"] is False and
                   hand[0]["expected_mm"]["end"] != hand[1]["expected_mm"]["end"])
                  if target=="WPT" else _same(hand[0],hand[1])))
    if not valid:
        fail("HAND_SEGMENT","HAND_D3:0 手调、原生 ID 或后续锁段不符")
    summary["manual_line_count"] = int(valid)
    details["routes"] = _route_changes(old,new,models,fail)
    details["retired"] = {k:uid for k,uid in old["ids"].items() if uid != new["ids"].get(k)}
    changes = {}
    for k in sorted(old["ids"].keys() | new["ids"].keys()):
        a,b = old["ids"].get(k),new["ids"].get(k)
        if a is None:
            op = "added"
        elif b is None:
            op = "removed"
        elif a != b:
            op = "replaced"
        else:
            left,right = (models[role]["PCB"].objects[a][1] for role in ("baseline","candidate"))
            op = "retained" if _same(left,right) else "modified"
        changes[k] = dict(before=a,after=b,action=op)
    details["objects"] = changes
    summary["objects"] = dict(Counter(v["action"] for v in changes.values()))
    summary["native_lock_records"] = sum(len(v["ids"]) for v in new["locks"].values())
    summary["routes"] = {k:len(v) for k,v in details["routes"].items()}
    summary["version_advanced"] = int(models["candidate"]["version"]) > int(models["baseline"]["version"])
    if target in ("WD","WU"):
        summary["warning"] = "仅装配分支的原生版号没有前进。须以父摘要、两份原件逐行差异和重开实导识别。"
    details["assembly_delta"] = _lineage(models,old,new,actual,fail)
