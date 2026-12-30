"""按实导轮廓做相邻版本差分、旧针接触检查和 75 窗等数错移。"""
from collections import Counter
from copy import copy
from io import BytesIO
import math
from zipfile import ZipFile

from shapely import Point, box, union_all
from shapely.affinity import translate

from artwork import GRID, digest, gerber, need
from measure import TINY


def contact(source, target):
    """针尖 0.25，径向误差 0.20。针位取源版本实盘中心，落点取目标版实露铜。"""
    needles = []
    for i in range(1,6):
        key = f"J2.{i}"
        xy = source.flashes["GTL"][key].xywh[:2]
        point = Point(xy)
        hits = []
        possible = []
        for name,region in target.contacts.items():
            if not region.is_empty and region.distance(point) <= .45:
                possible.append(name)
                if region.covers(point):
                    hits.append((name,point.distance(region.boundary)-.45))
        actual = hits[0][0] if len(hits) == 1 else None
        net = target.expected[actual]["net"] if actual else None
        desired = source.expected[key]["net"]
        item = {"needle":i,"xy":xy,"expected":desired, "pad":actual,"net":net,"possible":possible,
                "margin":hits[0][1] if actual else None}
        if actual:
            f = target.flashes["GTL"][actual]
            if f.kind=="C" and f.geo.difference(target.contacts[actual]).area<=TINY:
                item["circle_margin"] = f.radius - f.core.distance(point) - .45
        bare = target.metal["GTL"].intersection(target.plots["GTS"].image)
        if not possible:
            item["nearest_exposed"] = point.distance(bare)-.45
            item["state"] = "miss" if item["nearest_exposed"] > TINY else "uncertain"
        elif len(possible) != 1 or len(hits) != 1 or hits[0][1] < 0:
            item["state"] = "uncertain"
        else:
            roots = target.r["conduction"]["terminals"][actual]["roots"]
            islands = [piece for piece in target.r["conduction"]["islands"] if piece["root"] in roots]
            certain = (len(roots) == 1 and islands and all(p["nets"] == [net] for p in islands)
                       and net not in target.r["conduction"]["opens"])
            item["state"] = ("match" if net == desired else "wrong") if certain else "uncertain"
        needles.append(item)
    return needles


def drill_key(h):
    return h.category, tuple(sorted(h.core.coords)), h.radius


def compare(a,b):
    prefix = a.case + "→" + b.case
    same = a.case=="WM" and b.case in ("WD","WU") or (a.case,b.case)==("WU","WD")
    errors = []
    diff = {l:a.plots[l].image.symmetric_difference(b.plots[l].image).area for l in a.plots}
    cut_diff = {l:a.metal[l].symmetric_difference(b.metal[l]).area for l in a.metal}
    old = Counter(drill_key(h) for h in a.drill.values())
    new = Counter(drill_key(h) for h in b.drill.values())
    movements = {}
    added = sorted(set(b.expected)-set(a.expected))
    for key in sorted(set(a.expected) & set(b.expected)):
        f, g = a.flashes["GTL"].get(key), b.flashes["GTL"].get(key)
        if not f or not g:
            errors.append(f"{prefix} 缺铜盘 {key}")
            continue
        dx,dy = [v-u for u,v in zip(f.xywh[:2],g.xywh[:2])]
        if dx or dy:
            movements[key] = [dx,dy]
        goal = 0
        if a.case=="WP" and key.split(".")[0] in ("S1","D3","D4"):
            goal = .25
        if a.case=="WPT" and key.startswith("J2."):
            goal = 2.54
        if abs(dx-goal)>GRID+TINY or abs(dy)>GRID+TINY:
            errors.append(f"{prefix} 盘位变化 {key}")
    if diff["GKO"]>TINY:
        errors.append(f"{prefix} 板框变化")
    def axes(board):
        return Counter((l,tuple(sorted(f.core.coords)),f.radius)
                       for l in ("GTL","GBL") for f in board.plots[l].strokes)
    old_lines,new_lines=axes(a),axes(b)
    marks, glyph_deltas = {}, {}
    for mark in a.ref["silk"].keys() & b.ref["silk"].keys():
        src = a.r["silk"]["labels"].get(mark)
        dst = b.r["silk"]["labels"].get(mark)
        if src and dst:
            change = [v-u for u,v in zip(src["bounds"],dst["bounds"])]
            if any(abs(n)>TINY for n in change):
                marks[mark]=change
            goal = 0.
            if a.case=="WP" and a.ref["silk"][mark]["ref"] in ("S1","D3","D4"):
                goal = .25
            if a.case=="WPT" and a.ref["silk"][mark]["ref"]=="J2":
                goal = 2.54
            if max(abs(v-u) for u,v in zip((goal,0,goal,0),change)) > GRID+TINY:
                errors.append(f"{prefix} 标识位移 {mark}")
            glyph_a = a.plots["GTO"].image.intersection(box(*a.ref["silk"][mark]["bounds"]))
            glyph_b = b.plots["GTO"].image.intersection(box(*b.ref["silk"][mark]["bounds"]))
            projected = translate(glyph_a,xoff=goal)
            delta = projected.symmetric_difference(glyph_b).area
            glyph_deltas[mark] = delta
            if delta > GRID*max(projected.length,glyph_b.length)+TINY:
                errors.append(f"{prefix} 标识轮廓变化 {mark}")
    old_hand,new_hand=a.r.get("hand_track"),b.r.get("hand_track")
    if old_hand and new_hand:
        if old_hand["id"]!=new_hand["id"] or (a.case!="WP" and
                any(old_hand[k]!=new_hand[k] for k in ("layer","nets","width","ends","locked"))):
            errors.append(f"{prefix} 手调保护线变化")
    for key in a.ref["holes"]:
        if key not in a.drill or key not in b.drill or drill_key(a.drill[key])!=drill_key(b.drill[key]):
            errors.append(f"{prefix} 孔槽变化 {key}")
    if same:
        if old!=new or any(v>TINY for v in cut_diff.values()) or any(v>TINY for l,v in diff.items() if l!="GTP"):
            errors.append(f"{prefix} 孔槽、实铜、阻焊、丝印或非顶膏层变化")
        if b.case=="WU" and diff["GTP"]>TINY:
            errors.append(f"{prefix} 撤装未禁印对照与全装膏层不一致")
    result = {"pair":prefix,"events":errors,"layer_xor_mm2":diff, "after_drill_xor_mm2":cut_diff,
              "added_drills":(new-old).total(),"removed_drills":(old-new).total(),
              "axes":{"unchanged":(old_lines&new_lines).total(),"added":(new_lines-old_lines).total(),
                      "removed":(old_lines-new_lines).total()},
              "delta_xy":movements,"new_pads":added,"silk_delta":dict(sorted(marks.items())),
              "silk_aligned_xor_mm2":dict(sorted(glyph_deltas.items()))}
    if same and b.case=="WD":
        removed = a.plots["GTP"].image.difference(b.plots["GTP"].image)
        extra = b.plots["GTP"].image.difference(a.plots["GTP"].image)
        # WU 的七处禁止膏窗不会出现在合规膏窗索引里。直接以七枚真实铜盘核对
        # 一对一、1:1 的开口，既保留 WU 的误印判定，又独立验证前后差分。
        pads = {k:a.flashes["GTL"][k] for k in a.seven if k in a.flashes["GTL"]}
        missing = [k for k in a.seven if k not in pads or sum(
            f.geo.symmetric_difference(pads[k].geo).area<=TINY for f in a.plots["GTP"].flashes)!=1]
        intended = union_all([p.geo for p in pads.values()])
        xor = removed.symmetric_difference(intended).area
        result["removed_paste"] = {"mm2":removed.area, "nominal_delta":removed.area-6.10,
             "missing_or_non_unique":missing,
             "unexplained_mm2":xor,"added_mm2":extra.area,
             "per_pad":{k:removed.intersection(a.flashes["GTL"][k].geo).area
                        for k in a.seven if k in a.flashes["GTL"]}}
        if missing or xor>TINY or extra.area>TINY or len(a.plots["GTP"].flashes)-len(b.plots["GTP"].flashes)!=7:
            errors.append(f"{prefix} 禁膏差分非指定七处")
    return result


def contamination(board,spot):
    """分别测量误窗与铜、阻焊开口、丝印、已有膏窗之交。所有面积为平方毫米。"""
    mask = board.plots["GTS"].image
    ink = board.plots["GTO"].image
    all_paste = board.plots["GTP"].image
    lands = board.flashes["GTL"]
    other_windows = union_all([f.geo for f in board.plots["GTP"].flashes if f is not spot])
    windows = {k:{"line":f.line,"intersection":spot.geo.intersection(f.geo).area,
                  "gap":spot.geo.distance(f.geo)}
               for k,f in board.flashes["GTP"].items() if f is not spot}
    need(len(windows)==len(board.plots["GTP"].flashes)-1,"其余窗的位号未能一对一识别")
    nearest = min(v["gap"] for v in windows.values())
    exposed = mask.intersection(board.metal["GTL"])
    overlap = {k:spot.geo.intersection(f.geo).area for k,f in lands.items() if k in board.expected}
    intersected = [f for f in board.flashes["GTS"].values() if spot.geo.intersection(f.geo).area>TINY]
    exact=None
    if intersected and all(f.kind=="RoundRect" and spot.geo.covers(f.geo) for f in intersected):
        exact = spot.geo.area-sum(f.xywh[2]*f.xywh[3]-(4-math.pi)*f.radius**2 for f in intersected)
    elif any(f.geo.covers(spot.geo) for f in intersected):
        exact = 0.
    return {"window":spot.data(),"area":spot.geo.area,"paste_total":all_paste.area,
            "per_pad_mm2":overlap, "remaining_on_F1.1":lands["F1.1"].geo.intersection(all_paste).area,
            "touches":[k for k,v in overlap.items() if v>TINY],
            "other_paste_overlap":spot.geo.intersection(other_windows).area,
            "other_window_count":len(windows),"nearest_window_gap":nearest,
            "nearest_windows":[k for k,v in windows.items() if v["gap"]<=nearest+TINY],
            "intersecting_windows":[k for k,v in windows.items() if v["intersection"]>TINY],
            "other_windows":windows,
            "on_exposed_copper":spot.geo.intersection(exposed).area,
            "outside_mask":spot.geo.difference(mask).area,"area_from_macro":exact,
            "total_outside_mask":all_paste.difference(mask).area,
            "on_silk":spot.geo.intersection(ink).area,"total_on_silk":all_paste.intersection(ink).area,
            "nearest_silk":spot.geo.distance(ink)}


def inject(wm,wd,raw,mode):
    """只在内存修改 WD 原始 GTP。translate 移整个大窗，exchange 换成 WM 的小窗。"""
    need(mode in ("translate","exchange"),"未知故障模式")
    with ZipFile(BytesIO(raw)) as z:
        data = z.read(next(n for n in z.namelist() if n.endswith(".GTP")))
    source = wd.flashes["GTP"]["F1.1"]
    replacement = wm.flashes["GTP"]["Q2.E2"]
    lines = data.decode().splitlines(keepends=True)
    x,y = replacement.xywh[:2]
    w,h = (source if mode=="translate" else replacement).xywh[2:]
    aperture = next((a for a in wd.plots["GTP"].flashes
                     if a.kind == replacement.kind and math.dist(a.xywh[2:],(w,h)) < TINY), None)
    # 找不到同尺寸孔径时只在故障文本中引入新的矩形孔径。
    need(replacement.kind == "R", "Q2.E2 实导窗形变化")
    select = next(s for s in reversed(lines[:source.line-1]) if s.startswith("G54D"))
    cmd = "G54D999*\n"
    if aperture:
        cmd = next(s for s in reversed(lines[:aperture.line-1]) if s.startswith("G54D"))
    point=f"G01X{round(x*1e5)}Y{round(y*1e5)}D03*"
    if mode=="translate":
        before=lines[source.line-1]
        lines[source.line-1] = point+before[len(before.rstrip()):]
    else:
        lines[source.line-1] = cmd+point+"\n"+select
    if not aperture:
        need(not any("ADD999" in s for s in lines),"模拟孔径已占用")
        lines.insert(next(i for i,s in enumerate(lines) if s.startswith("G75*")),f"%ADD999R,{w:.5f}X{h:.5f}*%\n")
    changed = "".join(lines).encode()
    altered = copy(wd)
    altered.plots = dict(wd.plots,GTP=gerber(changed,"TOP_PASTE_MASK"))
    altered.events = []
    altered.flashes = {}
    altered.r = {}
    altered.index_lands()
    altered.surface()
    altered.silk()
    leaks = [e["item"] for e in altered.events if e["code"]=="RESIDUAL_PASTE"]
    absent = [e["item"] for e in altered.events if e["code"]=="MISSING_PASTE"]
    count = len(altered.plots["GTP"].flashes)
    faults = [f for f in altered.plots["GTP"].flashes if math.dist(f.xywh[:2],(x,y))<TINY]
    need(len(faults)==1 and math.dist(faults[0].xywh[2:],(w,h)) < TINY,"误窗尺寸或落位不符")
    actual=contamination(altered,faults[0])
    expected=["Q2.E1","Q2.E2"] if mode=="translate" else ["Q2.E2"]
    return {"source":"synthetic-memory","mode":mode,"original_sha256":digest(data),"fault_sha256":digest(changed),
            "overlap":actual, "origin":source.data(),"target":replacement.data(),
            "original_count":len(wd.plots["GTP"].flashes),"count":count,"missing":absent,
            "residual":leaks,"events":altered.events, "expected_rejection":(
                count==len(wd.plots["GTP"].flashes)==75 and sorted(leaks)==expected and absent==["F1.1"]
                and sorted(actual["touches"])==expected and actual["remaining_on_F1.1"]<=TINY
                and (actual["outside_mask"]>TINY)==(mode=="translate"))}
