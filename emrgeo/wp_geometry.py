"""Geometry and independent pad intent for the two-layer work-light exercise.

The nominal map identifies expected contacts. Only the Gerber and drill streams
may generate the post-drill image. CAM findings never alter the nominal map.
"""
from collections import Counter, defaultdict
from math import cos, isfinite, sin, tau

import shapely as sh

from wp_contract import DRILLS, LOCKED, PARENTS, marks, pads, placements
from . import lands
from .evidence import require, index, loads


def _contour(x, y, w, h, shape):
    if shape == "rect":
        return sh.box(x-w/2, y-h/2, x+w/2, y+h/2)
    dx = max(0, w-h)/2
    dy = max(0, h-w)/2
    require((shape == "circle" and w == h) or (shape == "oval" and w != h),
            "不支持的焊盘形状")
    axis = sh.LineString(((x-dx, y-dy), (x+dx, y+dy))) if dx or dy else sh.Point(x, y)
    return axis.buffer(min(w, h)/2, quad_segs=128)


def _intent(case):
    """Expected physical apertures, rotation and isolated terminals from the external brief."""
    sites, contacts = placements(case), defaultdict(list)
    for uid, row in pads(case).items():
        ref, pin = uid.split(".")
        angle = sites[ref]["pose"][2]
        x, y = row["center_mm"]
        w, h = row["size_mm"]
        form = row["shape"]
        poly = _contour(x, y, w, h, form)
        slot = row["process"] == "HAND"
        if slot:
            sx, sy, dw, dh = DRILLS[uid]
            require((sx, sy) == (x, y) and angle == 0, f"{uid} 槽盘定位异常")
        else:
            dw = dh = 0.
        if angle % 180:
            w, h = h, w
        terminal = "E" if ref in {"Q1", "Q2"} and pin in {"E1", "E2"} else pin
        contacts[ref].append(dict(
            uid=uid, pin=pin, terminal=terminal, process=row["process"],
            net=row["net"] or row["isolation"], electrical_net=row["net"],
            x=x, y=y, angle=angle, shape=form, w=w, h=h, r=0. if form == "rect" else min(w, h)/2,
            poly=[list(p) for p in list(poly.exterior.coords)[:-1]], layers=[1, 2] if slot else [1],
            paste=row["paste"], pad_type="thru_hole" if slot else "smd", drill=min(dw, dh),
            drill_w=dw, drill_h=dh, plated=True, mask_expansion_mm=.04,
            paste_expansion_mm=-.05 if ref == "D2" else 0.,
            layer_names=(["F.Cu", "B.Cu", "F.Mask", "B.Mask"] if slot else
                         ["F.Cu", "F.Mask"] + (["F.Paste"] if row["paste"] else []))))
    locators = [dict(uid=k, x=x, y=y, drill=d, drill_w=d, drill_h=h, plated=False, net="",
                     angle=0, layers=[], pad_type="npth", mask_expansion_mm=.04)
                for k, (x, y, d, h) in DRILLS.items() if k.startswith("J1.NP")]
    require(sites.keys() == contacts.keys(), "全量位置与逐盘契约不符")
    components = []
    for ref, target in sites.items():
        x, y, angle = target["pose"]
        box = sh.box(*target["body_mm"])
        state = "populated" if target["fit"] else ("non_bom_feature" if ref == "J2" else "dnp")
        components.append(dict(ref=ref, x=x, y=y, angle=angle, side="T", fit=target["fit"], assembly=state,
                               part_number=target["mpn"], pads=contacts[ref], net_tie_pad_groups=[],
                               body=[list(p) for p in list(box.exterior.coords)[:-1]],
                               body_basis="fixed component envelope"))
    return components, locators


def _mm(mil):
    require(type(mil) in (int, float) and isfinite(mil), "原生坐标无效")
    return mil * .0254


def _equal_mil(a, b):
    return (type(a) in (int, float) and type(b) in (int, float)
            and abs(a-b) <= 1e-8)


def _polygon(path, label):
    """Accept simple straight, closed contours only. Coordinates are native mil."""
    require(isinstance(path, list) and len(path) >= 9 and path[2] == "L" and
            len(path) % 2 == 1 and path[:2] == path[-2:], f"{label} 多边形未闭合或有曲线")
    nums = [_mm(v) for v in path[:2] + path[3:]]
    pts = list(zip(nums[::2], nums[1::2]))
    require(all(p != q for p, q in zip(pts, pts[1:])), f"{label} 多边形有退化边")
    shape = sh.Polygon(pts)
    require(not shape.is_empty and shape.area > 0 and shape.is_valid,
            f"{label} 多边形自交或无面积")
    return [list(pt) for pt in pts[:-1]]


def _copper(pcb, rb, nets):
    """Validate every physical primitive, separating layer 3 markings from electrical routes."""
    tracks, vias, fills, graphics = [], [], [], []
    for kind, key in (("LINE", "lines"), ("FILL", "copper"), ("VIA", "vias")):
        observations = index(rb.get(key, []), "id")
        require(pcb[kind].keys() == observations.keys(), f"{key} 原生与回读图元集合不符")
        for uid, disk in pcb[kind].items():
            item = observations[uid]
            net = disk["netName"]
            label = f"{kind} {uid}"
            require((item["net"] or "") == net and item["locked"] is disk["locked"]
                    and type(disk["locked"]) is bool, f"{label} 网络或锁态不符")
            base = dict(net=net, native_id=uid, fixed=disk["locked"])
            if kind == "VIA":
                require(net in nets and disk["viaType"] == "NORMAL" and not disk["unusedInnerLayers"]
                        and item["viaType"] == 0 and not item["blind"]
                        and _equal_mil(disk["centerX"], item["x"]) and _equal_mil(disk["centerY"], item["y"]),
                        f"{label} 不支持的孔跨或孔位、网络不符")
                d, hole = (_mm(disk[k]) for k in ("viaDiameter", "holeDiameter"))
                require(hole > 0 and (d-hole)/2 >= .15-1e-12 and
                        _matched_mil(disk["holeDiameter"], .30) and _matched_mil(disk["viaDiameter"], .65)
                        and all(_mm(disk[k]) + d/2 <= 0 for k in
                                ("topSolderExpansion", "bottomSolderExpansion")),
                        f"{label} 过孔孔径、环宽或盖油不符")
                for number, reported in (("viaDiameter", "diameter"), ("holeDiameter", "holeDiameter")):
                    require(_equal_mil(item[reported], 2*round(disk[number]/2, 1)),
                            f"{label} 原生孔径与回读直径不符")
                vias.append(dict(base, x=_mm(disk["centerX"]), y=_mm(disk["centerY"]),
                                 d=d, drill=hole, lo=1, hi=2))
                continue
            layer = disk["layerId"]
            require(type(layer) is int and item["layer"] == layer and layer in (1, 2, 3)
                    and _equal_mil(disk["width"], item["width"]), f"{label} 线宽或层不符")
            require((layer == 3 and not net) or (layer in (1, 2) and net in nets),
                    f"{label} 丝印误带网络或走线没有有效网络")
            if kind == "LINE":
                raw = [disk[n] for n in ("startX", "startY", "endX", "endY")]
                require(len(item["start"]) == len(item["end"]) == 2 and
                        all(_equal_mil(v, w) for v, w in zip(raw, item["start"]+item["end"])),
                        f"{label} 线端不符")
                a, b = list(map(_mm, raw[:2])), list(map(_mm, raw[2:]))
                width = round(_mm(disk["width"]), 3)
                require(_matched_mil(disk["width"], width) and width > 0 and a != b and layer in (1, 2),
                        f"{label} 宽度不在微米格、零长或非信号层走线")
                row = dict(base, layer=layer, w=width, a=a, b=b)
                tracks.append(row)
            else:
                require(disk["fillStyle"] == "SOLID" and not disk["isBridgingCopper"] and
                        item["fillMode"] == 0, f"{label} 非实心静态填充")
                path, = disk["path"]
                require(_path_equal(path, item["points"]), f"{label} 回读与原件填充路径不符")
                row = dict(base, layer=layer)
                if layer == 3:
                    op, x, y, r = path
                    require(op == "CIRCLE" and _mm(r) > 0, f"{label} 非圆形极性标记")
                    graphics.append(dict(row, center_mm=[_mm(x), _mm(y)], radius_mm=_mm(r),
                                         stroke_mm=_mm(disk["width"])))
                else:
                    require(layer == 2 and net == "GND" and disk["width"] == .2,
                            f"{label} 仅支持底层实心地铜")
                    fills.append(dict(row, poly=_polygon(path, label), holes=[], zone_index=0))
    require(len(vias) == rb["viaCount"], "过孔数与回读不符")
    return tracks, vias, fills, graphics


def _path_equal(a, b):
    return len(a) == len(b) and all(x == y if isinstance(x, str) else _equal_mil(x, y)
                                    for x, y in zip(a, b))


def _matched_mil(value, target_mm, step=.0001):
    return abs(_mm(value)-target_mm) <= step*.0254/2 + 1e-12


def _angle(value, target):
    return type(value) in (int, float) and abs((value-target+180) % 360 - 180) < 1e-8


def _pad(uid, pose, pad, view, target, conflicts, locked):
    """Check native local coordinates and independently rounded display, without modifying either."""
    x, y, a = pose
    slot = target["process"] == "HAND"
    rotation = 90 if slot else 0
    # The WP slots store a horizontal hole plus a relative angle of 90 degrees.
    # The API reports the already rotated dimensions. Allow no other pad-stack change.
    allowed = {"groupId", "layerId", "locked", "zIndex", "netName", "num", "centerX", "centerY",
               "padAngle", "hole", "defaultPad", "specialPad", "padOffsetX", "padOffsetY",
               "relativeAngle", "plated", "padType", "topSolderExpansion", "bottomSolderExpansion",
               "topPasteExpansion", "bottomPasteExpansion", "connectMode", "spokeSpace", "spokeWidth",
               "spokeAngle", "padLen"}
    require(pad.keys() <= allowed and pad["padType"] == "NORMAL" and pad["specialPad"] == []
            and pad["netName"] == "" and pad["relativeAngle"] == rotation
            and all(pad[k] == 0 for k in ("padAngle", "padOffsetX", "padOffsetY", "padLen"))
            and all(pad[k] is None for k in ("connectMode", "spokeSpace", "spokeWidth", "spokeAngle"))
            and pad["layerId"] == (12 if slot else 1) and pad["plated"] is True,
            f"{uid} 原生盘叠层、偏置或镀性不符")
    u, v = target["x"]-x, target["y"]-y
    dx, dy = {0: (u, v), 90: (v, -u), 180: (-u, -v), 270: (-v, u)}[a]
    require(all(_matched_mil(pad[k], t, 1e-7) for k, t in (("centerX", dx), ("centerY", dy))),
            f"{uid} 封装内相对位置不符")
    mask, paste = pad["topSolderExpansion"], pad["topPasteExpansion"]
    require(mask == pad["bottomSolderExpansion"] and _matched_mil(mask, .04, 1e-7)
            and paste == pad["bottomPasteExpansion"], f"{uid} 原生阻焊或膏层两面扩展不符")
    if slot:
        hole = pad["hole"]
        require(isinstance(hole, dict) and set(hole) == {"holeType", "width", "height"}
                and hole["holeType"] == "SLOT" and pad["locked"] is True
                and _matched_mil(hole["height"], target["drill_w"], 1e-7)
                and _matched_mil(hole["width"], target["drill_h"], 1e-7), f"{uid} 原生孔形、孔径或锁位不符")
    else:
        require(pad["hole"] is None, f"{uid} 不应有孔")
    kind = target["shape"]
    sym = {"rect": "RECT", "oval": "OVAL", "circle": "ELLIPSE"}[kind]
    raw, api = pad["defaultPad"], view["shape"]
    require(set(raw) == ({"padType", "width", "height", "radius"} if kind == "rect" else
                         {"padType", "width", "height"}) and raw.get("radius", 0) == 0
            and raw["padType"] == api[0] == sym and api[3:] == ([0] if kind == "rect" else []),
            f"{uid} 存盘或回读盘形不符")
    require(all(_matched_mil(raw[k], target[t], 1e-7) and _matched_mil(api[i], target[t], .1)
                for i, (k, t) in enumerate((("width", "w"), ("height", "h")), 1)),
            f"{uid} 存盘或回读盘尺寸不符")
    require(len(view["center"]) == 2 and all(_matched_mil(v, target[k], .1)
            for v, k in zip(view["center"], ("x", "y"))) and _angle(view["rotation"], a)
            and view["layer"] == pad["layerId"] and view["plated"] is True
            and view["relativeAngle"] == rotation and view["offset"] == [0, 0]
            and view["special"] == [] and view["padType"] == 0 and view["locked"] is locked,
            f"{uid} 回读位置、面别、镀性、锁态或旋转不符")
    if slot:
        require(len(view["hole"]) == 3 and view["hole"][0] == "SLOT" and
                _equal_mil(view["hole"][1], pad["hole"]["height"]) and
                _equal_mil(view["hole"][2], pad["hole"]["width"]), f"{uid} 回读旋转槽孔不符")
    else:
        require(view["hole"] is None, f"{uid} 意外的回读孔")
    expansion = view["expansion"]
    for face in ("top", "bottom"):
        for kind, value in (("Solder", mask), ("Paste", paste)):
            require(_matched_mil(expansion[face+kind+"Mask"], _mm(value), .1),
                    f"{uid} 原生开窗与 0.1 mil 显示不符")
    valid = (_matched_mil(paste, target["paste_expansion_mm"], 1e-7) if target["paste"] else
             min(target["w"], target["h"]) + 2*_mm(paste) <= 0.)
    if not valid:
        # Keep measuring the actual CAM even for a real failed unmasked DNP run.
        conflicts.append(dict(code="WP_NATIVE_PASTE", message="原生盘开膏与独立实装意图不符",
                              uid=uid, expected=target["paste"], expansion_mm=_mm(paste)))


def _locators(fills, disk, locators):
    """Locked layer-12 CIRCLE cutouts and their two independent mask polygons."""
    result = {}
    for key, row in fills.items():
        face = row["layerId"]
        require(row["locked"] is True and row["netName"] == row["preNet"] == ""
                and row["networkList"] == [] and row["isBridgingCopper"] is False
                and face in (5, 6, 12) and row["fillStyle"] == "SOLID"
                and row["width"] == .2, f"{key} 非预期的定位孔图元")
        path, = row["path"]
        if face == 12:
            kind, x, y, r = path
            require(kind == "CIRCLE" and _matched_mil(r, .30, 1e-7), f"{key} 非 0.60 mm 定位孔")
            pt = _mm(x), _mm(y)
        else:
            poly = _polygon(path, key)
            require(len(poly) == 512, f"{key} 定位孔阻焊多边形不完整")
            pt = sh.Polygon(poly).centroid.coords[0]
        candidate, = [p for p in locators if abs(p["x"]-13.-pt[0]) < 2e-9 and
                     abs(p["y"]-5.79-pt[1]) < 2e-9]
        label = candidate["uid"]
        if face != 12:
            for i, (x, y) in enumerate(poly):
                angle = i*tau/512
                require(abs(x - (candidate["x"]-13.+.34*cos(angle))) < 1.271e-9 and
                        abs(y - (candidate["y"]-5.79+.34*sin(angle))) < 1.271e-9,
                        f"{label} 定位孔阻焊顶点 {i} 不符")
        entry = result.setdefault(label, dict(api_returned=False, plated=False, layers={}))
        require(str(face) not in entry["layers"], f"{label} 定位孔图元重复")
        entry["layers"][str(face)] = key
        if face == 12:
            entry["native_mm"] = [_mm(disk[k])+v for k, v in zip(("x", "y"), pt)]
            entry["delta_mm"] = [a-candidate[k] for k, a in zip(("x", "y"), entry["native_mm"])]
    require(result.keys() == {p["uid"] for p in locators} and
            all(set(p["layers"]) == {"5", "6", "12"} for p in result.values()),
            "需要两个独立的原生无铜孔和四个双面阻焊图元")
    return result


def _sites(case, pcb, library, rb, components, locators, conflicts):
    placed = index(rb["after"], "ref")
    detail = index(rb["detail"], "id")
    inst = index(rb["after"], "id")
    require(inst.keys() == pcb["COMPONENT"].keys() and placed.keys() == placements(case).keys(),
            "图板或预期位号清单不符")
    links = {}
    for key, row in pcb["PAD_NET"].items():
        tag, parent, num, uid = loads(key)
        require(tag == "PAD_NET" and (parent, uid) not in links, f"{parent} 重复盘网")
        links[parent, uid] = num, row["padNet"]
    raw, errors = {}, []
    for comp in components:
        ref = comp["ref"]
        x, y, angle = pose = [comp[k] for k in ("x", "y", "angle")]
        item = placed[ref]
        ident, fp = item["id"], item["fp"]
        disk = pcb["COMPONENT"][ident]
        layer, rx, ry, ra = item["position"]
        locked = ref == "J1" if case == "WP" else ref in LOCKED
        require(layer == disk["layerId"] == 1 and _angle(ra, angle) and _angle(disk["angle"], angle)
                and _matched_mil(rx, x) and _matched_mil(ry, y)
                and _matched_mil(disk["x"], x) and _matched_mil(disk["y"], y)
                and disk["locked"] is item["locked"] is locked and item["bom"] is comp["fit"]
                and disk["attrs"]["Unique ID"] == item["unique"], f"{ref} 原生位置、实例、装配或锁定不符")
        package = library[fp]["META"]["META"]["title"]
        require(item["other"]["Footprint"] == package, f"{ref} 回读封装与原生不符")
        comp.update(value=item["other"]["Value"], package=package, fixed=locked, native_id=ident)
        expected = index(comp["pads"], "pin")
        if ref == "J1":
            raw.update(_locators(library[fp]["FILL"], disk, locators))
        else:
            require(not library[fp]["FILL"], f"{ref} 额外的封装填充")
        require(Counter(p["num"] for p in library[fp]["PAD"].values()) == Counter(expected.keys()),
                f"{ref} 原生封装盘或定位孔数不符")
        for pid, pad in library[fp]["PAD"].items():
            num = pad["num"]
            p = expected[num]
            uid = p["uid"]
            view = detail.pop(ident + pid, None)
            require(view and (view["ref"], view["number"], view["parent"], view["net"]) ==
                    (ref, num, ident, p["electrical_net"]) and
                    links.pop((ident, pid), None) == (num, p["electrical_net"]), f"{uid} 盘号或网络不符")
            _pad(uid, pose, pad, view, p, conflicts, locked)
            center = lands.absolute(dict(pose=[disk["x"], disk["y"], angle]),
                                    (pad["centerX"], pad["centerY"]))
            absolute = list(map(_mm, center))
            drifts = [actual-p[k] for actual, k in zip(absolute, ("x", "y"))]
            errors.extend(map(abs, drifts))
            raw[uid] = dict(id=ident+pid, native_mm=absolute, delta_mm=drifts,
                            api_mil=None if not view else view["center"], api_returned=bool(view),
                            plated=pad["plated"], native_hole=pad["hole"], angle=pad["relativeAngle"],
                            native_paste_expansion_mil=pad["topPasteExpansion"],
                            native_mask_expansion_mil=pad["topSolderExpansion"])
            if p["process"] == "HAND":
                shape, hole = pad["defaultPad"], pad["hole"]
                ring = min(_mm(shape["width"]-hole["height"]), _mm(shape["height"]-hole["width"]))/2
                raw[uid].update(disk_annular_mm=ring, disk_annular_margin_mm=ring-.15)
    require(not detail and not links, "有未关联的焊盘回读或原生网络映射")
    return dict(native_pads=len(rb["detail"]), native_npth=len(locators), pad_measurements=raw,
                disk_pad_max_error_mm=max(errors),
                locator_source="定位孔来自封装内 12 层无铜圆形 FILL，器件焊盘 API 未返回。另核钻表和双面阻焊。")


def _text(case, pcb, rb):
    refs = {uid for uid, d in pcb["ATTR"].items() if d["valueVisible"] or d["keyVisible"]}
    require(not refs and not rb["silk"] and not rb.get("orientation"), "存在未核验的额外属性丝印")
    notes = index(rb["notes"], "id")
    require(notes.keys() == pcb["STRING"].keys(), "原生丝印文字 ID 与重开不符")
    source = [v for v in marks(case).values() if v["shape"] == "TEXT"]
    by_text = index(source, "label")
    require(Counter(t["text"] for t in notes.values()) == Counter(by_text.keys()), "丝印文字集合不符")
    result = []
    for uid, item in notes.items():
        body = pcb["STRING"][uid]
        expected = by_text[item["text"]]
        left, bottom, right, top = expected["box_mm"]
        require(body["text"] == item["text"] and body["layerId"] == item["layer"] == 3
                and body["angle"] == item["angle"] == 0 and not body["mirror"] and not body["reverse"]
                and body["locked"] is item["locked"] and body["origin"] == "CENTER_MIDDLE"
                and item["align"] == 5 and _matched_mil(body["x"], (left+right)/2)
                and _matched_mil(body["y"], (bottom+top)/2)
                and all(_equal_mil(body[k], item[v]) for k, v in
                        (("x", "x"), ("y", "y"), ("fontSize", "height"), ("strokeWidth", "width"))),
                f"{uid} 丝印内容、位置或显示属性不符")
        result.append({**item, **{k: _mm(item[k]) for k in ("x", "y", "height", "width")}})
    return result


def _frame(pcb, rb):
    from .board import _bounds

    rows = index(rb["outline"], "id")
    require(pcb["POLY"].keys() == rows.keys(), "板框及丝印 POLY 集合不符")
    graphics = []
    for key, item in rows.items():
        raw = pcb["POLY"][key]
        path = raw["path"]
        require(item["layer"] == raw["layerId"] and item["locked"] is raw["locked"]
                and not raw["netName"] and not item["net"] and raw["polyType"] == "NORMAL"
                and _equal_mil(raw["width"], item["width"]) and _path_equal(path, item["points"]),
                f"{key} 板框或丝印 POLY 回读不符")
        if raw["layerId"] == 11:
            require(raw["locked"] is True and _bounds(path) == (0, 0, 58000, 34000),
                    "原生或回读板框不是指定的锁定 58 × 34 mm 闭合框")
        else:
            require(raw["layerId"] == 3 and len(path) == 5 and path[2] == "L",
                    f"{key} 丝印应为顶层直线")
            graphics.append(dict(native_id=key, layer=3, fixed=raw["locked"],
                                 a=list(map(_mm, path[:2])), b=list(map(_mm, path[3:])),
                                 w=_mm(raw["width"])))
    require(len(rows) == len(graphics) + 1, "需要唯一板外框")
    return graphics


def build(plan, rb, spec, profile, pcb, library):
    from .board import _native_stack

    case = spec["revision"]
    require(case in PARENTS and rb["variant"] == case and plan["case"] == case,
            "工作灯工程、计划与回读版次不符")
    require(profile == {"assembly": {"non_bom_features": ["J2"]},
                        "rules": {"clearance": .15, "edge": .50}}, "工作灯几何规则、裸测位或板边改变")
    _native_stack(pcb, rb)
    components, locators = _intent(case)
    active = {p["electrical_net"] for c in components for p in c["pads"] if p["electrical_net"]}
    require(Counter(tuple(loads(k)) for k in pcb["NET"]) ==
            Counter(("NET", net) for net in active | {""}), "原生网络集合不符")
    conflicts = []
    proof = _sites(case, pcb, library, rb, components, locators, conflicts)
    tracks, vias, fills, graphics = _copper(pcb, rb, active)
    graphics.extend(_frame(pcb, rb))
    require(tracks and vias and fills and graphics, "缺少走线、过孔、底层填充或丝印图元")
    notes = _text(case, pcb, rb)
    spacing = rb["rules"]["config"]["config"]["Spacing"]["Safe Spacing"]["safeClearance"]
    matrix = spacing["tables"]["1"]
    require(spacing["unit"] == "mm" and spacing["isSetDefault"] is True and matrix["status"] == 1
            and spacing["row"][0] == spacing["column"][0] == "Track"
            and spacing["row"][8] == "Slot Region", "未确认原生默认间距表")
    clear = matrix["content"][0][0]
    slot_track = matrix["content"][8][0]
    require(all(type(v) in (float, int) and isfinite(v) for v in (clear, slot_track))
            and clear >= .1524-1e-12 and slot_track >= .29972-1e-12, "原生间距下限低于已知规则")
    rules = dict(profile["rules"], hole_gap=.30, npth_gap=.20, annular=.15,
                 slot_track=max(slot_track, .29972), clearance=max(clear, profile["rules"]["clearance"]))
    zone = dict(layer=2, net="GND", kind="static", clearance=.30, connect_pads="solid", priority=1,
                poly=[[0., 0.], [58., 0.], [58., 34.], [0., 34.]], holes=[])
    check = dict(proof, geometry="land-v1", worklight=True, native_verified=not conflicts,
                 native_tracks=len(tracks), native_vias=len(vias), static_ground_fills=len(fills),
                 silk_graphics=graphics, conflicts=conflicts,
                 spacing_mm=dict(brief_clearance=profile["rules"]["clearance"],
                                 native_track_clearance=clear, native_slot_track=slot_track),
                 basis="独立逐盘意图、原生位置与盘库、重开读数。扣钻导通和印刷见制造核验。")
    board = dict(id=spec["board"], units="mm", layers=2, layer_z_mm=None, layer_names=["TOP", "BOTTOM"],
                 outline=[[0., 0.], [58., 0.], [58., 34.], [0., 34.]], cutouts=[], rules=rules,
                 nets=sorted({p["net"] for c in components for p in c["pads"]}), keepouts=[],
                 components=components, locators=locators, zones=[zone], fills=fills, tracks=tracks,
                 vias=vias, silk=notes, geometry_check=check, package_features=[], extra_copper=[],
                 pairs=[], loops=[], domains=[], protections=[], intent_units="mm")
    check.update(lands.nominal(board))
    return board
