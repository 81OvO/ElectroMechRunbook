"""Measure same-face clearances to actual drills and named post-drill copper (mm)."""
from collections import defaultdict
from math import hypot, isfinite
import re

import numpy as np
import shapely as sh

from .util import EPS_MM, positive_area


class _Copper:
    def __init__(self, cam):
        self.rows = cam["fills"]
        self.layer = defaultdict(list)
        self.cache = {}
        for j, f in enumerate(self.rows):
            self.layer[f["layer"]].append(j)

    def poly(self, j):
        if j not in self.cache:
            f = self.rows[j]
            g = sh.Polygon(f["poly"], f.get("holes", []))
            if g.is_empty or not g.is_valid or g.area <= 0:
                raise ValueError(f"invalid post-drill copper piece {j}")
            sh.prepare(g)
            self.cache[j] = g
        return self.cache[j]


def _info(w):
    return {k: w[k] for k in ("id", "side", "layer", "pads", "nets", "refs", "line")
            if k in w}


def _offer(nearest, key, gap, row):
    if key not in nearest or nearest[key]["gap_mm"] > gap:
        nearest[key] = dict(row, gap_mm=gap)


def _limit(left, right):
    a, b = sh.total_bounds(left), sh.total_bounds(right)
    return hypot(max(a[2], b[2]) - min(a[0], b[0]), max(a[3], b[3]) - min(a[1], b[1])) + 1


def _foreign(copper, layer, windows, near, result):
    """Check every attributable aperture, merging copper pieces per window and net."""
    known = [w for w in windows if w["nets"] or "locator" in w]
    ids = [j for j in copper.layer[layer] if copper.rows[j]["net"]]
    if not known or not ids:
        return
    poly = np.asarray([w["poly"] for w in known])
    tree = sh.STRtree(poly)
    maximum = _limit(poly, [copper.poly(i) for i in ids])
    # Search every foreign pair inside the warning band, then grow the band only
    # if a global nearest witness is still missing. Large fills are prepared once.
    radius = near
    while True:
        grouped = {}
        search = radius + EPS_MM
        for i in ids:
            g = copper.poly(i)
            net = copper.rows[i]["net"]
            a, b, x, y = g.bounds
            candidates = tree.query(sh.box(a - search, b - search, x + search, y + search))
            candidate = np.array([k for k in candidates if net not in known[k]["nets"]], dtype=int)
            if not len(candidate):
                continue
            hits = candidate[sh.dwithin(g, poly[candidate], search)]
            for k, gap in zip(hits, sh.distance(g, poly[hits])):
                gap = float(gap)
                entry = grouped.setdefault((int(k), net), dict(gap_mm=gap, pieces=[], intersections=[]))
                if gap < entry["gap_mm"]:
                    entry.update(gap_mm=gap, pieces=[], intersections=[])
                if gap == entry["gap_mm"]:
                    entry["pieces"].append(i)
                    if gap == 0:
                        entry["intersections"].append(g.intersection(poly[k]))
        if radius >= maximum or any(e["gap_mm"] > EPS_MM for e in grouped.values()):
            break
        radius = min(maximum, max(0.1, radius * 4))
    for (k, net), r in sorted(grouped.items()):
        contact = sh.union_all(r.pop("intersections"))
        row = dict(_info(known[k]), foreign_net=net, area_mm2=float(contact.area), **r)
        if r["gap_mm"] <= EPS_MM and not positive_area(contact):
            row["tangent"] = True
        _offer(result["nearest"], "foreign", r["gap_mm"], row)
        if r["gap_mm"] > EPS_MM:
            _offer(result["nearest"], "foreign_positive", r["gap_mm"], row)
        if r["gap_mm"] <= near + EPS_MM:
            result["foreign"].append(row)


def _index_board(board):
    pads, smd = {}, defaultdict(list)
    for c in board["components"]:
        ref = c["ref"]
        for i, p in enumerate(c["pads"]):
            key = f"{ref}.{p['pin']}" if str(p.get("pin") or "") else f"{ref}.@{i}"
            uid = p.get("uid") or key
            if uid in pads:
                raise ValueError(f"duplicate pad UID {uid}")
            pads[uid] = ref, p
            if p.get("drill") or not p.get("poly") or p.get("pad_type", "smd") != "smd":
                continue
            for ly in set(p["layers"]) & {1, board["layers"]}:
                smd[ly].append(dict(pad=key, uid=uid, net=p["net"],
                                    poly=sh.Polygon(p["poly"], p.get("holes", ()))))
    return pads, smd


def _unbound_smd(copper, smd):
    """Require positive-area same-net copper evidence for each surface-mount face."""
    missing = []
    for layer, pads in sorted(smd.items()):
        indices = copper.layer[layer]
        tree = sh.STRtree([copper.poly(i) for i in indices])
        for pad in pads:
            shape, net = pad["poly"], pad["net"]
            candidates = tree.query(shape, predicate="intersects")
            if not net or not any(copper.rows[indices[j]]["net"] == net
                                  and positive_area(shape.intersection(tree.geometries[j]))
                                  for j in candidates):
                missing.append(dict(uid=pad["uid"], layer=layer, net=net))
    return missing


def _bores(board, cam, pads):
    holes, seen = [], set()
    for drill in cam["drills"]:
        uid = drill["expected"]
        a, b, r = drill["a"], drill["b"], drill["d"] / 2
        axis = sh.Point(a) if tuple(a) == tuple(b) else sh.LineString([a, b])
        if (not isfinite(r) or r <= 0 or not axis.is_valid or not 1 <= drill["lo"] <=
                drill["hi"] <= board["layers"] or uid in seen):
            raise ValueError(f"invalid or duplicate drill {uid}")
        seen.add(uid)
        via = re.fullmatch(r"v(\d+)", uid)
        meta = dict(hole=uid, hole_net=drill.get("net", ""), a_mm=a, b_mm=b, drill_mm=drill["d"],
                    plated=drill["plated"], lo=drill["lo"], hi=drill["hi"])
        outer = None
        if via:
            idx = int(via[1])
            if idx >= len(board["vias"]) or uid in pads:
                raise ValueError(f"unknown or ambiguous via {uid}")
            v = board["vias"][idx]
            outer = v["d"] / 2
            if not drill["plated"] or not isfinite(outer) or outer <= r or v["net"] != drill["net"]:
                raise ValueError(f"invalid via annulus {uid}")
            meta["land_mm"] = v["d"]
        elif uid in pads:
            ref, p = pads[uid]
            meta["component_pad"] = f"{ref}.{p['pin']}"
        holes.append(dict(meta=meta, axis=axis, radius=r, outer=outer))
    if any(f"v{i}" not in seen for i in range(len(board["vias"]))):
        raise ValueError("missing via in post-drill inventory")
    return holes


def _matches(holes, polygons, near):
    """All contacts, near misses and exact minima of axis-distance minus radius.

    A slot's axis is the complete segment between its drill endpoints. The
    search includes the largest outer radius, even if tool diameters differ.
    """
    if not holes or not polygons:
        return
    axes = np.asarray([h["axis"] for h in holes])
    shapes = np.asarray(polygons)
    tree = sh.STRtree(shapes)
    maximum = _limit(axes, shapes)
    bore = np.asarray([h["radius"] for h in holes])
    land = np.asarray([h["outer"] or h["radius"] for h in holes])
    radius = max(near, 0.1)
    while True:
        i, j = tree.query(axes, predicate="dwithin", distance=radius + land + EPS_MM)
        dist = sh.distance(axes[i], shapes[j])
        gap = dist - bore[i]
        if radius >= maximum or (len(gap) and np.any((gap > EPS_MM) & (gap <= radius + EPS_MM))):
            break
        radius = min(maximum, radius * 4)
    for a, b, d in zip(i, j, dist):
        yield holes[a], int(b), float(d)


def _outside_bore(shape, axis, radius):
    # Maximum distance from a convex axis occurs at a vertex.
    return np.max(sh.distance(axis, sh.points(sh.get_coordinates(shape)))) > radius + EPS_MM


def _check_bores(holes, windows, near, result, via):
    key = "via_drill" if via else "component_drill"
    nearest = result["nearest"]
    for h, j, distance in _matches(holes, [w["poly"] for w in windows], near):
        w = windows[j]
        data = dict(_info(w), **h["meta"])
        gap = distance - h["radius"]
        _offer(nearest, key, gap, data)
        if gap > EPS_MM:
            _offer(nearest, key + "_positive", gap, data)
        if gap <= near + EPS_MM:
            result[key].append(dict(data, gap_mm=gap, tangent=abs(gap) <= EPS_MM))
        if not via:
            continue
        land_gap = distance - h["outer"]
        _offer(nearest, "via_land", land_gap, data)
        if land_gap >= -EPS_MM:
            continue
        # A split aperture may have one part wholly inside the bore and
        # another wholly beyond the outer land, neither touching the ring.
        if gap < 0 and not any(part.distance(h["axis"]) < h["outer"] - EPS_MM and
                               _outside_bore(part, h["axis"], h["radius"])
                               for part in sh.get_parts(w["poly"])):
            continue
        same = data["hole_net"] in w["nets"] if w["nets"] else None
        result["via_land"].append(dict(data, same_net=same, gap_mm=land_gap, drill_gap_mm=gap))


def _component_lands(holes, pads, layer, windows, result):
    """Component annuli include rectangular and slotted connector pads."""
    if not windows:
        return
    tree = sh.STRtree([w["poly"] for w in windows])
    for h in holes:
        meta = h["meta"]
        if meta["hole"] not in pads or not meta["plated"]:
            continue
        _, p = pads[meta["hole"]]
        if layer not in p["layers"] or not p.get("poly"):
            continue
        land = sh.Polygon(p["poly"]).difference(h["axis"].buffer(h["radius"], quad_segs=128))
        for j in sorted(tree.query(land, predicate="intersects")):
            w = windows[j]
            overlap = land.intersection(w["poly"])
            if overlap.area > 0 and _outside_bore(overlap, h["axis"], h["radius"]):
                key = "component_land" if positive_area(overlap) else "component_land_roundoff"
                result.setdefault(key, []).append(dict(_info(w), **meta, area_mm2=overlap.area))


def _summary(kind, out, near, findings):
    total = out["windows"]
    summary = {}
    for key in ("foreign", "foreign_positive", "via_drill", "component_drill", "via_land"):
        minimum = out["nearest"].get(key, {}).get("gap_mm")
        summary[f"{kind}_min_{key}_mm"] = minimum
    for key, label in (("via_drill", "过孔钻边"), ("component_drill", "元件孔钻边"),
                       ("foreign", "异网扣钻铜")):
        rows = out[key]
        overlap = [r for r in rows if r["gap_mm"] < -EPS_MM or
                   (r.get("area_mm2", 0) > 0 and not r.get("tangent"))]
        close = [r for r in rows if r["gap_mm"] > EPS_MM]
        touch = len(rows) - len(overlap) - len(close)
        summary[f"{kind}_{key}_pairs"] = len(overlap)
        summary[f"{kind}_near_{key}_pairs"] = len(close)
        summary[f"{kind}_{key}_tangent_pairs"] = touch
        if key != "foreign":
            summary[f"{kind}_{key}_holes"] = len({r["hole"] for r in overlap})
        for face, name in (("T", "top"), ("B", "bottom")):
            summary[f"{kind}_{key}_{name}_pairs"] = sum(r["side"] == face for r in overlap)
        if kind == "mask" and key == "component_drill":
            unintended = [r for r in overlap if r["hole_net"] not in r["nets"]
                          and not (not r["plated"] and r["pads"] == [r["hole"]])]
            if unintended:
                findings.append(dict(code="MASK_COMPONENT_NET", pairs=len(unintended),
                                     message=f"{len(unintended)} 对元件孔与异网或归属不明阻焊窗相交，"
                                             "需复查开窗意图及孔处理。"))
            continue
        if not rows:
            continue
        minimum = min(r["gap_mm"] for r in rows)
        findings.append(dict(code=f"{kind}_{key}".upper(),
                             message=(f"{kind} 共 {total} 窗，{label}压窗 {len(overlap)} 对、"
                                      f"相切 {touch} 对、正距 ≤{near:g} mm 有 {len(close)} 对。"
                                      "核对逐窗位号、孔处理与对位公差。"),
                             windows=total, overlaps=len(overlap), tangencies=touch,
                             close=len(close), gap_mm=minimum, threshold_mm=near))
    rings = out["via_land"]
    summary[f"{kind}_via_land_pairs"] = len(rings)
    summary[f"{kind}_same_net_via_land_pairs"] = sum(r["same_net"] is True for r in rings)
    summary[f"{kind}_component_land_pairs"] = len(out["component_land"])
    if rings:
        findings.append(dict(code=f"{kind}_VIA_LAND".upper(), windows=total, pairs=len(rings),
                             message=f"{kind} 共 {total} 窗，过孔环重叠 {len(rings)} 对。"
                                     "见设计外径与钻图位置，盖油、堵孔及吸锡风险待核。"))
    if kind == "paste" and out["component_land"]:
        count = len(out["component_land"])
        findings.append(dict(code="PASTE_COMPONENT_LAND", windows=total, pairs=count,
                             message=f"元件孔环与 {total} 个膏窗中的开口相交 {count} 对，"
                                     "孔内印膏意图与焊料量待核。"))
    return summary


def screen(ctx, windows):
    """Return a JSON-compatible screen without changing input dictionaries."""
    board, cam = ctx["board"], ctx["cam"]
    near = ctx.get("profile", {}).get("assembly", {}).get("near_window_mm", 0.010)
    if type(near) not in (float, int) or not isfinite(near) or near <= 0:
        raise ValueError("near_window_mm must be finite and positive")
    copper = _Copper(cam)
    pads, smd = _index_board(board)
    holes = _bores(board, cam, pads)
    faces, seen = defaultdict(list), set()
    for w in windows:
        if (w["id"] in seen or w["kind"] not in ("mask", "paste") or
                (w["side"], w["layer"]) not in (("T", 1), ("B", board["layers"])) or
                w["poly"].is_empty or w["poly"].area <= 0):
            raise ValueError("invalid aperture identity, shape or layer")
        seen.add(w["id"])
        faces[w["kind"], w["layer"]].append(w)
    findings, smd_hits, details = [], [], {}
    vias = [h for h in holes if h["outer"] is not None]
    summary = dict(via_holes=len(vias), component_holes=len(holes) - len(vias),
                   smd_pad_faces=sum(map(len, smd.values())), near_window_mm=near)
    for kind in ("mask", "paste"):
        out = dict(windows=0, nearest={}, faces={}, foreign=[], via_drill=[], component_drill=[],
                   via_land=[], component_land=[], unassigned=[])
        for layer in (1, board["layers"]):
            group = faces[kind, layer]
            out["windows"] += len(group)
            out["unassigned"].extend(w["id"] for w in group if not w["nets"] and "locator" not in w)
            eligible = [h for h in holes if h["meta"]["lo"] <= layer <= h["meta"]["hi"]]
            via = [h for h in eligible if h["outer"] is not None]
            other = [h for h in eligible if h["outer"] is None]
            out["faces"]["T" if layer == 1 else "B"] = dict(
                layer=layer, windows=len(group), via_holes=len(via), component_holes=len(other),
                via_window_pairs=len(group) * len(via), component_window_pairs=len(group) * len(other))
            _foreign(copper, layer, group, near, out)
            _check_bores(via, group, near, out, True)
            _check_bores(other, group, near, out, False)
            _component_lands(other, pads, layer, group, out)
            if kind == "mask":
                targets = smd[layer]
                for h, k, dist in _matches(via, [p["poly"] for p in targets], near):
                    gap = dist - h["radius"]
                    if gap <= EPS_MM:
                        p = targets[k]
                        paste = [w for w in faces["paste", layer] if p["pad"] in w["pads"]]
                        space, opening = min(((h["axis"].distance(w["poly"]) - h["radius"], w["id"])
                                              for w in paste), default=(None, None))
                        smd_hits.append(dict(h["meta"], layer=layer, pad=p["pad"], uid=p["uid"],
                                             pad_net=p["net"], gap_mm=gap, tangent=abs(gap) <= EPS_MM,
                                             paste_windows=len(paste), nearest_pad_paste=opening,
                                             nearest_pad_paste_gap_mm=space))
        if out["unassigned"]:
            findings.append(dict(code=f"{kind}_UNKNOWN_NET".upper(),
                                 message=f"{kind} 有 {len(out['unassigned'])} 窗无网络归属，未判异网。"))
        summary.update(_summary(kind, out, near, findings))
        details[kind] = out
    summary.update(via_smd_holes=len({r["hole"] for r in smd_hits}),
                   via_smd_pairs=len(smd_hits), component_paste_holes=summary["paste_component_drill_holes"],
                   via_smd_min_pad_paste_gap_mm=min((r["nearest_pad_paste_gap_mm"] for r in smd_hits
                                                     if r["nearest_pad_paste_gap_mm"] is not None), default=None))
    if smd_hits:
        findings.append(dict(code="VIA_SMD", pairs=len(smd_hits), vias=len(vias),
                             message=f"{summary['via_smd_holes']}/{len(vias)} 个过孔钻边触及贴片盘，"
                                     "见逐盘明细，热孔用途、塞孔盖油、热性能与吸锡待核。"))
    missing = _unbound_smd(copper, smd)
    summary["unbound_smd_faces"] = len(missing)
    if missing:
        findings.append(dict(code="SMD_COPPER_UNKNOWN", count=len(missing),
                             message=f"{len(missing)} 个贴片焊盘面缺少同层同网扣钻铜，工艺证据不足",
                             unverified="核对焊盘与扣钻实铜归属，不能以空数据判通过"))
    anonymous = len(cam.get("unassigned_fills", []))
    summary["unassigned_copper"] = anonymous
    if anonymous:
        findings.append(dict(code="WINDOW_COPPER_UNKNOWN", pieces=anonymous,
                             message=f"{anonymous} 块铜未归网，未包括在异网筛查中，待复核"))
    return dict(status="unknown" if missing or anonymous else "warn" if findings else "pass",
                summary=summary, findings=findings,
                mask=details["mask"], paste=details["paste"], via_smd=smd_hits, unbound_smd=missing,
                drill_tangency_epsilon_mm=EPS_MM,
                basis=["完整开口对同层扣钻命名铜，按窗与网归并。只列正距阈值以内明细，最小正距独立扩搜。",
                       "孔距为至钻图轴段的距离减半径，轴入窗后限于负半径。外环按设计直径、钻图轴段及内径。",
                       "贴片盘及元件孔盘取设计轮廓。元件孔环扣除每象限 128 段近似的钻孔。"
                       "未判定过孔热用途及焊臂。",
                       "几何信号不证明工艺合格、热传导或可制造性。"])
