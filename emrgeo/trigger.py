"""Geometry for the single-ended crossed trigger channels, millimetres throughout."""
from collections import Counter
from math import cos, dist, sin, tau

import shapely as sh

from trigger import CONTACTS, DNP, LOCKS, PARTS, PROFILE, WINDOWS, fitted
from . import lands
from .evidence import index, require
from .metal.image import as_polygon
from .wp_delta import _axes, _images, _owners, _pads, _surface
from .wp_geometry import _contour, _matched_mil, _mm, _pad


def _components(plan, rb, library, case, findings):
    fitted_map = fitted(case)
    parts = index(rb["after"], "ref")
    detail = index(rb["detail"], "id")
    result = []
    for ref, pose in plan["sites"].items():
        x, y, angle = pose
        part = parts[ref]
        fit = ref in fitted_map
        state = "populated" if fit else "non_bom_feature" if ref in CONTACTS else "dnp"
        group = []
        for pid, disk in library[part["fp"]]["PAD"].items():
            key = part["id"] + pid
            view = detail.pop(key)
            uid = ref + "." + disk["num"]
            pad = plan["pads"][uid]
            net = pad["net"]
            require(view["net"] == net and view["ref"] == ref and view["number"] == disk["num"],
                    uid + " 原生盘与网络不符")
            cx, cy = pad["center"]
            w, h = pad["size"]
            contour = _contour(cx, cy, w, h, pad["shape"])
            if angle % 180:
                w, h = h, w
            row = dict(uid=uid, pin=disk["num"], terminal=disk["num"],
                       process="SMD" if ref not in CONTACTS else "CONTACT",
                       net=net or "NC/" + uid, electrical_net=net, x=cx, y=cy,
                       angle=angle, shape=pad["shape"], w=w, h=h, r=w/2 if pad["shape"]=="circle" else 0.,
                       poly=list(map(list, contour.exterior.coords[:-1])), layers=[1], paste=fit,
                       pad_type="smd", drill=0., drill_w=0., drill_h=0., plated=True,
                       mask_expansion_mm=.04, paste_expansion_mm=0.,
                       layer_names=["F.Cu", "F.Mask"] + (["F.Paste"] if fit else []))
            _pad(uid, pose, disk, view, row, findings, part["locked"] or disk["locked"])
            group.append(row)
        result.append(dict(ref=ref, x=x, y=y, angle=angle, fixed=part["locked"], side="T",
                           fit=fit, assembly=state, part_number=part.get("mpn", "-"),
                           package=part["other"]["Footprint"], pads=group, net_tie_pad_groups=[]))
    require(not detail and len(result) == 21, "缺失物理盘或位号")
    return result


def _planes(rb):
    # In this version the native POURED cache stores 10 mil coordinates. The
    # Gerber writer renders each semicircle of these two reliefs as 13 chords.
    # Match the native contour against that grid, including both voids. The
    # metal engine always takes copper itself from the actual Gerber stream.
    result = []
    for region in rb["planeEnd"]["regions"]:
        fill, = region["fills"]
        outer, first, second = fill["path"]
        require(fill["width"] == 0 and fill["fill"] is True and outer[2] == "L"
                and len(outer) == 11 and outer[:2] == outer[-2:], "内层填充轮廓不受支持")
        coordinates = outer[:2] + outer[3:-2]
        poly = [[x * .254, y * .254] for x,y in zip(coordinates[::2], coordinates[1::2])]
        holes = []
        for row in (first, second):
            require(len(row) == 10 and row[2:4] == row[6:8] == ["ARC",180]
                    and row[:2] == row[-2:] and row[1] == row[5] and row[4]>row[0],
                    "反焊盘不是两段半圆")
            x, y, radius = (row[0]+row[4])*.127, row[1]*.254, (row[4]-row[0])*.127
            require(abs(radius-.65814)<.00001, "反焊盘半径改变")
            holes.append([[x+radius*cos(i*tau/26),y+radius*sin(i*tau/26)] for i in range(26)])
        result.append(dict(net="GND", layer=region["layer"]-13, poly=poly, holes=holes))
    return result


def build(plan, rb, spec, profile, pcb, library):
    case = spec["revision"]
    require(profile == PROFILE and not spec["options"] and rb["variant"] == case == plan["case"]
            and rb["mode"] == "trigger" and plan["size"] == [54, 48] and plan["referenceClearance"] == .15,
            "四层触发板清单、尺寸或检查口径不符")
    findings = []
    components = _components(plan, rb, library, case, findings)
    for issue in findings:
        issue["code"] = "TRIGGER_NATIVE_PASTE"
    tracks, vias, notes = [], [], []
    seen = {}
    for key, obj in plan["objects"].items():
        kind = obj["kind"]
        native_id = rb["mapping"][key]
        disk = pcb[kind][native_id]
        require(disk["locked"] is obj["lock"], key + " 锁定项不符")
        base = dict(native_id=native_id, fixed=disk["locked"], label=key)
        if kind in ("LINE", "VIA"):
            require(disk["netName"] == obj["net"], key + " 网络不符")
            base.update(net=obj["net"])
        if kind == "LINE":
            require(disk["layerId"] == obj["layer"] in (1,2) and _matched_mil(disk["width"], obj["width"]),
                    key + " 线层或线宽不符")
            points = [[disk[p+c] for c in "XY"] for p in ("start", "end")]
            endpoints = sorted([obj["start"], obj["end"]])
            require(all(_matched_mil(q,t) for p,e in zip(sorted(points),endpoints) for q,t in zip(p,e)),
                    key + " 原生线段端点不符")
            tracks.append(dict(base, a=obj["start"], b=obj["end"], w=obj["width"],
                               layer=1 if obj["layer"] == 1 else 4))
        elif kind == "VIA":
            require(all(_matched_mil(disk[k], obj[v]) for k,v in (
                ("centerX","x"), ("centerY","y"), ("holeDiameter","hole"), ("viaDiameter","diameter")))
                and all(_mm(disk[k]) <= -obj["diameter"]/2 for k in ("topSolderExpansion","bottomSolderExpansion")),
                key + " 原生贯通孔尺寸、位置或盖油不符")
            vias.append(dict(base, x=obj["x"], y=obj["y"], drill=obj["hole"], d=obj["diameter"], lo=1, hi=4))
        elif kind == "STRING":
            require(disk["text"] == obj["text"] and disk["layerId"] == 3, key + " 丝印内容或层不符")
            notes.append(dict(base, text=disk["text"], layer=3, x=_mm(disk["x"]), y=_mm(disk["y"])))
        elif kind == "POLY":
            require(obj["points"] == [[0,0],[54,0],[54,48],[0,48],[0,0]] and disk["layerId"] == 11
                    and obj["lock"] is True, "板框不符")
        else:
            raise ValueError("未支持图元 " + key)
        seen[native_id] = key
    require(set(seen) == {k for tag in ("LINE","VIA","POLY","STRING","FILL") for k in pcb[tag]},
            "图元映射不完整")
    stack = rb["stackup"]["layers"]
    z, depth = [], 0.
    for layer in stack:
        thickness = _mm(layer["thickness"])
        if layer["kind"] == "copper":
            z.append(depth + thickness/2)
        depth += thickness
    require(len(z)==4 and all(x<y for x,y in zip(z,z[1:])), "铜层中心高度不完整")
    spacing = rb["rules"]["config"]["config"]["Spacing"]["Safe Spacing"]["safeClearance"]
    clear = spacing["tables"]["1"]["content"][0][0]
    require(spacing["unit"] == "mm" and clear >= .1524-1e-12, "未核原生间距")
    rules = dict(profile["rules"], clearance=max(clear,.15), hole_gap=.30, npth_gap=.2, annular=.15)
    check = dict(trigger=True, geometry="land-v1", native_verified=not findings, conflicts=findings,
                 native_tracks=len(tracks), native_vias=len(vias), native_pads=len(plan["pads"]))
    board = dict(id=spec["board"], units="mm", layers=4, layer_z_mm=z, layer_names=["TOP","L2","L3","BOTTOM"],
                 outline=plan["objects"]["POLY/BOARD"]["points"][:-1], cutouts=[], rules=rules,
                 nets=sorted({p["net"] for c in components for p in c["pads"]}), keepouts=[],
                 components=components, locators=[], zones=[], fills=_planes(rb), tracks=tracks,
                 vias=vias, silk=notes, geometry_check=check, package_features=[], extra_copper=[],
                 pairs=[], loops=[], domains=[], protections=[], intent_units="mm")
    check.update(lands.nominal(board))
    return board



def plane_operations(text, label, layer, board):
    """Read the narrow CLI profile with an additional stroked plane perimeter.

    The exporter plots one region, four straight borders and a pair of CCW
    semicircles around each of the two signal antipads. Keep all eight strokes
    as plane copper. They are neither traces nor part of the G36 comparison.
    """
    import re
    from .metal.decode import _layer, _stroke, _tick
    require(text.count("G36*") == text.count("G37*") == text.count("G75*") == 1
            and "%LPC" not in text and text.index("G75*") < text.index("G36*"),
            "要求单一区域、正片、多象限圆弧")
    prefix, rest = text.split("G37*")
    strokes, end = rest.split("G04 Copper End*")
    lines = strokes.strip().splitlines()
    code = re.fullmatch(r"G54D(\d+)\*", lines.pop(0))
    require(code and len(lines) == 11, "内层外框与反焊盘描边数量不符")
    aperture, = re.findall(r"(?m)^%ADD"+code[1]+r"C,(\d+\.\d+)\*%\r?$",prefix)
    width = float(aperture)
    require(width == .2032, "地铜描边宽度改变")
    rows = list(_layer(prefix+"G37*\nG04 Copper End*"+end,label,layer))
    require(Counter(q["kind"] for q in rows) == Counter(region=1, via=len(board["vias"])),
            "内层除了铺铜和过孔还有未支持的原语")
    model, = (f for f in board["fills"] if f["layer"] == layer)
    outer = [_tick(p) for p in model["poly"]]
    def coordinate(line, op):
        m = re.fullmatch(r"G01X(-?\d{1,9})Y(-?\d{1,9})D0"+op+r"\*",line)
        require(m, "内层直线描边语法不符")
        return int(m[1]), int(m[2])
    def rim(geom, i):
        return dict(kind="plane_stroke", section="Copper", layer=layer, geom=geom,
                    dark=True, net="GND", raw_index=i, uid=f"p{layer}:{i}")
    points = [coordinate(line,"2" if i==0 else "1") for i,line in enumerate(lines[:5])]
    require(points == outer+outer[:1], "地铜边线与重铺边界不符")
    for i,(p,q) in enumerate(zip(points,points[1:])):
        rows.append(rim(_stroke([x/1e5 for x in p],[x/1e5 for x in q],width),i))
    for j,hole in enumerate(model["holes"]):
        group = lines[5+j*3:8+j*3]
        start = coordinate(group[0],"2")
        require(start == _tick(hole[13]), "反焊盘描边起点与原生弧不符")
        for side,line in enumerate(group[1:]):
            m = re.fullmatch(r"G03X(-?\d{1,9})Y(-?\d{1,9})I(-?\d{1,9})J0D01\*",line)
            require(m, "反焊盘仅支持水平直径两段逆时针半圆")
            x,y,offset = map(int, m.groups())
            require(start == (x - 2*offset,y) and (x,y) == _tick(hole[13*side])
                    and offset == (65814 if side==0 else -65814), "反焊盘描弧端点或圆心偏移不符")
            c = sh.Point((x-offset)/1e5,y/1e5)
            radius = abs(offset)/1e5
            ring = c.buffer(radius+width/2,quad_segs=128).difference(
                c.buffer(radius-width/2,quad_segs=128))
            ymin, ymax = (-1, c.y) if not side else (c.y, 49)
            # The complementary strokes have the same endpoints and width.
            # The round caps are fully contained in their combined annulus.
            rows.append(rim(ring.intersection(sh.box(-1,ymin,55,ymax)),4+2*j+side))
            start = (x,y)
    return rows



def references(ctx):
    """Check single-ended ground coverage on actual post-drill copper."""
    board, cam = ctx["board"], ctx["cam"]
    require(cam["post_drill"] is True and cam["mode"] == "raw" and not cam["additional_model_copper"]
            and not cam["plates_inferred_from_board"] and cam["archive_sha256"] == ctx["archive_sha256"],
            "参考地需要本版实导扣钻实铜")
    failures, coverage, returns, loops = [], [], [], []
    tracks, vias = (index(board[k], "label") for k in ("tracks","vias"))
    pads = {p["uid"]: p for c in board["components"] for p in c["pads"]}
    def verify(valid, code, message, **detail):
        if not valid:
            failures.append(dict(code=code, message=message, **detail))
    def xy(v):
        return v["x"], v["y"]
    def at(name):
        return xy(vias["VIA/"+name])
    def ground(layer):
        regions = [as_polygon(q) for q in cam["fills"] if q["net"] == "GND" and q["layer"] == layer]
        verify(len(regions)==1, "TRIGGER_GND", "相邻参考层需要单块地铜", layer=layer, pieces=len(regions))
        return sh.union_all(regions)
    planes = {i: ground(i) for i in (2,3)}
    require({k for k,v in vias.items() if v["net"] != "GND"} == {"VIA/SIGNAL_N","VIA/SIGNAL_S"},
            "应仅有两处信号换层孔")
    for side in ("N","S"):
        sig, ret = at("SIGNAL_"+side), at("RETURN_"+side)
        spacing = dist(sig, ret)
        require(sig[1] == ret[1] and sig[0] > ret[0], "只支持西侧回地孔")
        for layer, g in planes.items():
            # The plot relief radius is 0.65814 minus the 0.10160 radial
            # overdraw. Bound its innermost edge against the measured plane.
            gap = g.distance(sh.Point(sig))
            unbroken = sh.box(ret[0]+.151,ret[1]-.1,sig[0]-.557,sig[1]+.1)
            arc = sh.Point(ret).buffer(.23,quad_segs=64).exterior
            link = dict(end=side, layer=layer, pitch_mm=spacing, clearance_radius_mm=gap,
                        bridge_width_mm=.20, connected=g.covers(unbroken) and g.covers(arc))
            returns.append(link)
            verify(.71 < spacing <= 1.2 and abs(gap-.55654) <= .00005 and link["connected"],
                   "TRIGGER_RETURN", "换层地孔、反焊盘或 0.20 mm 回地铜带不符", **link)
    nets = {"IN1","IN2","DRV1","DRV2","OUT1","OUT2"}
    def measure(uid, net, layer, footprint):
        reference = 2 if layer == 1 else 3
        required = footprint.buffer(.15,quad_segs=64)
        if net == "OUT2":
            for end in ("N","S"):
                required = required.difference(sh.Point(at("SIGNAL_"+end)).buffer(.557,quad_segs=128))
        off = required.difference(planes[reference]).area
        row = dict(id=uid, net=net, layer=layer, reference=reference, uncovered_mm2=off)
        coverage.append(row)
        verify(off<=1e-12, "TRIGGER_REFERENCE", "信号铜外扩 0.15 mm 投影缺地", **row)
    for uid,t in tracks.items():
        if t["net"] in nets:
            measure(uid,t["net"],t["layer"],sh.LineString([t["a"],t["b"]]).buffer(t["w"]/2,quad_segs=64))
    for uid,p in pads.items():
        if p["net"] in nets:
            measure(uid,p["net"],1,sh.Polygon(p["poly"]))
    cross = tracks["LINE/CROSS:0"]
    xing = sh.LineString([cross["a"],cross["b"]]).intersection(sh.union_all([
        sh.LineString([v["a"],v["b"]]) for v in tracks.values() if v["net"]=="OUT1"]))
    verify(cross["layer"]==4 and xing.geom_type=="Point" and not xing.is_empty
           and all(g.covers(xing.buffer(.275)) for g in planes.values()),
           "TRIGGER_CROSS", "两路交叉点或双层连续地不符")
    for i in (1,2):
        u, c = f"U{i}.3", f"C{i}.2"
        supply = [tracks[f"LINE/DECOUPLE{i}:{j}"] for j in (0,1)]
        require(all(t["layer"]==1 and t["net"]=="V3P3" for t in supply)
                and tuple(supply[0]["a"]) == xy(pads[f"C{i}.1"]) and supply[0]["b"] == supply[1]["a"]
                and tuple(supply[1]["b"]) == xy(pads[f"U{i}.5"]), "去耦分支断开")
        feed = sum(dist(t["a"],t["b"]) for t in supply)
        back = 0.
        for end in (u,c):
            t = tracks[f"LINE/{end}:0"]
            require(t["net"]=="GND" and t["layer"]==1 and tuple(t["b"])==at(end)
                    and tuple(t["a"])==xy(pads[end]), "回地支线未接对应的孔与盘")
            back += dist(t["a"],t["b"])
        to_plane = board["layer_z_mm"][1] - board["layer_z_mm"][0]
        span = dist(at(u),at(c))
        strip = sh.LineString([at(u),at(c)]).buffer(.1,cap_style="flat")
        for end in (u,c):
            strip = strip.difference(sh.Point(at(end)).buffer(.151,quad_segs=64))
        continuous = planes[2].covers(strip)
        back += span + 2*to_plane
        loop = dict(channel=i, supply_mm=feed, return_mm=back, total_mm=feed+back, plane_mm=span,
                    vertical_mm=2*to_plane, continuous=continuous)
        loops.append(loop)
        verify(continuous and feed<=3 and back<=5 and feed+back<=7,
               "TRIGGER_DECOUPLE", "去耦供电、回地或总长不符合约定", **loop)
    return dict(status="fail" if failures else "pass", release=False, findings=failures,
                summary=dict(pairs=0, single_ended_channels=2, signal_vias=2,
                             projection_checks=len(coverage), return_checks=len(returns),
                             missing_area_mm2=sum(q["uncovered_mm2"] for q in coverage),
                             max_loop_mm=max(q["total_mm"] for q in loops)),
                crossing_mm=list(xing.coords) if xing.geom_type=="Point" else None,
                coverage=coverage, returns=returns, decoupling=loops,
                scope="按已与实导核对的信号盘、线外扩 0.15 mm，扣除两个换层孔自身半径 0.557 mm 的反焊盘例外。"
                      "回地查 0.20 mm 铜带。去耦按中心线、铜层中心深度及地孔连线。未证阻抗、波形、抗扰或实物。")



def compare_images(previous, current):
    a, b = previous["board"], current["board"]
    old, pastes_a, drills_a = _images(previous)
    new, pastes_b, drills_b = _images(current)
    layers = {key: _surface(old[key], new[key]) for key in (
        "copper_L1", "copper_L2", "copper_L3", "copper_L4", "mask_T", "mask_B",
        "silk_T", "silk_B", "paste_T", "paste_B")}
    removed, added = _owners(pastes_a - pastes_b), _owners(pastes_b - pastes_a)
    delta = _pads(a, b)
    issues = []
    def expect(condition, code, message, **detail):
        if not condition:
            issues.append(dict(code=code, message=message, **detail))
    if previous["spec"]["revision"] == "AM":
        for key, layer in layers.items():
            if key != "paste_T":
                expect(layer["same_operations"] and layer["same_area_shape"], "TRIGGER_LAYER_DRIFT",
                       "撤装只允许改顶膏", layer=key)
        expect(drills_a == drills_b and _axes(a) == _axes(b), "TRIGGER_ROUTE_DRIFT", "撤装发生线孔变化")
        expect(removed == WINDOWS and not added, "TRIGGER_PASTE_DELTA", "应只撤 R5、HL1 四处顶膏窗",
               expected_removed=WINDOWS, actual_removed=removed, actual_added=added)
        expect(not delta["added"] and not delta["removed"] and sorted(delta["updated"]) == WINDOWS
               and all(d == {"paste": [True,False]} for d in delta["updated"].values()),
               "TRIGGER_PAD_DRIFT", "减装应保留铜盘、位置和网络")
    else:
        targets = {"J4.1","J4.2","J4.3","D4.1","D4.2"}
        expect(not delta["added"] and not delta["removed"] and set(delta["updated"]) == targets
               and all(set(d)=={"x"} and abs(d["x"][1]-d["x"][0]-3)<1e-10 for d in delta["updated"].values()),
               "TRIGGER_MOVE", "应仅将 J4、D4 东移 3 mm")
        expect(removed == added == ["D4.1","D4.2"], "TRIGGER_MOVED_PASTE", "D4 两膏窗应随移")
        expect(sum((drills_b-drills_a).values()) == sum((drills_a-drills_b).values()) == 3,
               "TRIGGER_VIA_MOVE", "J4、D4 的三个地孔应随移")
    return dict(layers=layers, pads=delta, paste_removed=removed, paste_added=added,
                drills=dict(same=drills_a == drills_b, added=sum((drills_b-drills_a).values()),
                            removed=sum((drills_a-drills_b).values())),
                same_track_geometry=_axes(a)==_axes(b),
                basis="逐层扣钻实铜、钻表、阻焊、丝印和膏窗。改版移动的膏窗记作原位删除和新位增加。"),issues

