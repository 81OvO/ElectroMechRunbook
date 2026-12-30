"""Bind each physical opening to a pad, independently checking paste over no-fit pads."""
from collections import Counter, defaultdict
from dataclasses import dataclass
from math import isfinite

import shapely as sh

from .util import EPS_MM, REGISTRATION_MM, positive_area


@dataclass(frozen=True)
class Land:
    ref: str
    uid: str
    label: str
    net: str
    state: str
    copper: sh.Polygon
    xy: tuple
    # Keys indicate demanded plots. None means shape expansion is unspecified.
    demand: dict


def _state(component, contacts):
    ref = component["ref"]
    fit = component.get("fit")
    dnp = component.get("dnp")
    if any(x is not None and type(x) is not bool for x in (fit, dnp)):
        raise ValueError(f"{ref} fit/dnp 应为布尔或空值")
    state = (component.get("assembly") or "").strip().lower()
    if dnp is True or state == "dnp":
        if fit is True or ref in contacts or dnp is False or state not in ("", "dnp"):
            raise ValueError(f"{ref} 不装与其他装配属性冲突")
        return "dnp"
    if ref in contacts or state == "non_bom_feature":
        if fit is True or state not in ("", "non_bom_feature"):
            raise ValueError(f"{ref} 非 BOM 触点与其他装配属性冲突")
        return "non_bom_feature"
    if state in ("manual", "hand", "hand_solder"):
        return "manual"
    if state not in ("", "populated") or (fit is False and state == "populated"):
        raise ValueError(f"{ref} 装配属性冲突或不支持")
    return "populated" if state or fit is True else "unspecified"


def _demand(pad, layer, state, copper):
    result = {}
    for kind in ("mask", "paste"):
        if kind == "paste" and state in ("dnp", "non_bom_feature"):
            continue
        names = pad.get("layer_names", [])
        suffix = "." + kind.capitalize()
        face = "F" if layer == 1 else "B"
        enabled = pad.get(kind, kind == "mask")
        if type(enabled) is not bool:
            raise ValueError(f"{pad.get('uid')} {kind} 应为布尔")
        if names:
            enabled = "*" + suffix in names or face + suffix in names
        if not enabled:
            continue
        shift = pad.get(kind + "_expansion_mm")
        if shift is None:
            result[kind] = None
        else:
            if type(shift) not in (float, int) or not isfinite(shift):
                raise ValueError(f"无效扩展量 {pad.get('uid')}")
            expected = copper.buffer(shift, quad_segs=64) if shift else copper
            if expected.is_empty or not expected.is_valid:
                raise ValueError(f"开窗要求与扩展量冲突 {pad.get('uid')}")
            result[kind] = expected
    return result


def catalog(board, options):
    outer = (1, board["layers"])
    lands = {layer: [] for layer in outer}
    names = options.get("non_bom_features", [])
    if not isinstance(names, list) or len(names) != len(set(names)):
        raise ValueError("non_bom_features 应为不重复的触点位号列表")
    contacts, states, ids = set(names), {}, set()
    if board.get("package_features"):
        raise ValueError("尚不支持独立封装图元开窗或分窗")
    for part in board["components"]:
        ref = part["ref"]
        if not isinstance(ref, str) or not ref or ref in states:
            raise ValueError(f"重复或空位号 {ref!r}")
        states[ref] = state = _state(part, contacts)
        for pad in part["pads"]:
            label = f"{ref}.{pad['pin']}"
            uid = pad.get("uid", label)
            if not uid or uid in ids:
                raise ValueError(f"无效或重复焊盘 {uid}")
            ids.add(uid)
            poly = sh.Polygon(pad["poly"], pad.get("holes", ()))
            if poly.is_empty or not poly.is_valid or poly.area <= 0:
                raise ValueError(f"焊盘轮廓无效 {uid}")
            cx, cy = poly.centroid.coords[0]
            xy = (pad.get("x", cx), pad.get("y", cy))
            if not all(isfinite(v) for v in xy):
                raise ValueError(f"焊盘坐标无效 {uid}")
            for layer in outer:
                if layer in pad["layers"]:
                    process = "manual" if pad.get("process") == "HAND" else state
                    lands[layer].append(Land(ref, uid, label, pad["net"], process, poly, xy,
                                             _demand(pad, layer, process, poly)))
    # Mechanical mask apertures have an owner but no electrical net. They
    # never create copper, assembly parts or terminals in the metal graph.
    for hole in board.get("locators", []):
        uid = hole["uid"]
        xy = (hole["x"], hole["y"])
        disk = sh.Point(xy).buffer(hole["drill"]/2, quad_segs=128)
        mask = disk.buffer(hole["mask_expansion_mm"], quad_segs=128)
        for layer in outer:
            lands[layer].append(Land(uid.split(".")[0], uid, uid, "", "locator",
                                     disk, xy, {"mask": mask}))
    if contacts - states.keys():
        raise ValueError(f"非 BOM 触点位号不存在 {sorted(contacts - states.keys())}")
    return lands, states


def _contour(shape, expected):
    # Test both directions so a smaller concentric aperture, an enlarged one
    # and a shape swap with the same bounding box are all detectable.
    outside = shape.difference(expected.buffer(REGISTRATION_MM, quad_segs=16))
    missing = expected.difference(shape.buffer(REGISTRATION_MM, quad_segs=16))
    if positive_area(outside) or positive_area(missing):
        return dict(outside_mm2=outside.area, missing_mm2=missing.area,
                    expected_area_mm2=expected.area, expected_bounds_mm=expected.bounds)
    return None


def _exposed(window, contacts, exposed):
    """Count an overlap even when the printed window belongs to a neighbour."""
    for land in contacts:
        if land.state not in ("dnp", "non_bom_feature", "unspecified", "manual", "locator"):
            continue
        piece = land.copper.intersection(window["poly"])
        if positive_area(piece):
            exposed.append(dict(ref=land.ref, state=land.state, pad=land.label,
                                window=window["id"], side=window["side"], layer=window["layer"],
                                line=window["line"], over_land_mm2=piece.area, bounds_mm=piece.bounds))


def assign(windows, lands, states):
    ledger, mismatches, exposed = [], [], []
    summary, findings = {}, []
    for layer, pads in lands.items():
        face = "top" if layer == 1 else "bottom"
        tree = sh.STRtree([p.copper for p in pads])
        centers = sh.STRtree([sh.Point(p.xy) for p in pads])
        for kind in ("mask", "paste"):
            rows = [w for w in windows if w["layer"] == layer and w["kind"] == kind]
            targets = [p for p in pads if kind in p.demand]
            summary[f"{kind}_{face}_windows"] = len(rows)
            key = kind + "_expected"
            summary[key] = summary.get(key, 0) + len(targets)
            used = Counter()
            for w in rows:
                geom = w["poly"]
                center = geom.centroid
                crosses = [pads[i] for i in sorted(tree.query(geom, predicate="intersects"))]
                candidates = centers.query(center, predicate="dwithin", distance=REGISTRATION_MM + EPS_MM)
                pad = pads[candidates[0]] if len(candidates) == 1 else None
                # Preserve raw Gerber location for both assigned and stray windows.
                w.update(pads=[pad.label] if pad else [], refs=[pad.ref] if pad else [],
                         nets=[pad.net] if pad and pad.net else [])
                entry = {k: w[k] for k in ("id", "kind", "side", "layer", "line", "op",
                                             "tool", "pads", "refs", "nets")}
                entry.update(bounds_mm=geom.bounds, area_mm2=geom.area, xy_mm=center.coords[0],
                             touched_pads=[p.label for p in crosses], contour_checked=False)
                if pad:
                    entry.update(uid=pad.uid, centroid_delta_mm=center.distance(sh.Point(pad.xy)))
                    if pad.state == "locator":
                        entry["locator"] = w["locator"] = pad.uid
                if not pad or kind not in pad.demand:
                    mismatches.append(dict(window=w["id"], layer=layer, kind=kind,
                                           reason="unexpected" if len(candidates) <= 1 else "ambiguous",
                                           line=w["line"], pads=w["pads"], xy_mm=center.coords[0]))
                else:
                    used[pad.uid] += 1
                    if pad.demand[kind] is not None:
                        entry["contour_checked"] = True
                        diff = _contour(geom, pad.demand[kind])
                        if diff:
                            mismatches.append(dict(reason="contour", window=w["id"], uid=pad.uid,
                                                   layer=layer, kind=kind, line=w["line"], **diff))
                ledger.append(entry)
                if kind == "paste":
                    _exposed(w, crosses, exposed)
            for pad in targets:
                if used[pad.uid] != 1:
                    mismatches.append(dict(uid=pad.uid, kind=kind, layer=layer, reason="count",
                                           expected=1, observed=used[pad.uid], xy_mm=pad.xy))

    dnp = sorted(r for r, s in states.items() if s == "dnp")
    unspecified = sorted(r for r, s in states.items() if s == "unspecified")
    missing_data = [e["id"] for e in ledger if not e["nets"] and "locator" not in e]
    for kind in ("mask", "paste"):
        summary[kind + "_windows"] = sum(e["kind"] == kind for e in ledger)
        summary[kind + "_contours_checked"] = sum(e["kind"] == kind and e["contour_checked"] for e in ledger)
    dnp_hits = [row for row in exposed if row["state"] == "dnp"]
    excluded = [row for row in exposed if row["state"] != "dnp"]
    summary.update(dnp_refs=len(dnp), dnp_paste_refs=len({r["ref"] for r in dnp_hits}),
                   dnp_paste_windows=len({r["window"] for r in dnp_hits}),
                   excluded_paste_windows=len({r["window"] for r in excluded}),
                   unassigned_windows=len(missing_data), unspecified_refs=len(unspecified),
                   intent_mismatches=len(mismatches),
                   contour_mismatches=sum(m["reason"] == "contour" for m in mismatches))
    for records, code, label in ((dnp_hits, "DNP_PASTE", "禁印位号"),
                                 (excluded, "EXCLUDED_PASTE", "手焊盘、触点或装配属性不明的位号")):
        refs = defaultdict(set)
        for r in records:
            refs[r["ref"]].add(r["window"])
        for ref, ids in sorted(refs.items()):
            findings.append(dict(code=code, ref=ref, windows=len(ids), window_ids=sorted(ids),
                                 message=f"{label} {ref} 的焊盘上有 {len(ids)} 个实导膏窗",
                                 risk="残锡、锡珠或焊点桥连", unverified="最终钢网和首件未核"))
    if mismatches:
        findings.append(dict(code="WINDOW_INVENTORY", count=len(mismatches),
                             message=f"{len(mismatches)} 处开窗与意图不符，见 inventory.mismatches",
                             unverified="需复核漏窗、额外开窗、偏心、轮廓或分窗意图"))
    if missing_data:
        findings.append(dict(code="WINDOW_OWNER", count=len(missing_data),
                             message=f"{len(missing_data)} 个实导开口无法唯一归网，异网覆盖待复核"))
    if unspecified:
        findings.append(dict(code="ASSEMBLY_UNSPECIFIED", refs=unspecified,
                             message="装配意图未明确，请区分非 BOM 触点、禁印、手装和实装"))
    fail = bool(mismatches or exposed)
    return dict(status="fail" if fail else "unknown" if findings else "pass",
                summary=summary, findings=findings, ledger=ledger, mismatches=mismatches,
                unassigned=missing_data, dnp_refs=dnp, dnp_paste=dnp_hits, excluded_paste=excluded,
                assembly_counts=dict(Counter(states.values())), registration_mm=REGISTRATION_MM)
