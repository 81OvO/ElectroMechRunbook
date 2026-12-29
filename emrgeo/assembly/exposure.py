"""Screen same-face paste beyond solder openings and openings beyond the plan outline."""
from collections import defaultdict

import shapely as sh

from .util import REGISTRATION_MM, positive_area


def _difference(row, base, kind):
    shape = row["poly"]
    if base.covers(shape):
        return None
    raw = shape.difference(base)
    if not positive_area(raw):
        return None
    inner = raw.difference(base.buffer(REGISTRATION_MM, quad_segs=8))
    return dict(window=row["id"], kind=row["kind"], side=row["side"], layer=row["layer"],
                pads=row["pads"], comparison=kind, area_mm2=raw.area,
                beyond_guard_mm2=inner.area, exceeds_guard=positive_area(inner), bounds_mm=raw.bounds)


def screen(ctx, windows):
    by_face = defaultdict(list)
    for w in windows:
        by_face[w["side"], w["kind"]].append(w)
    rows, findings = [], []
    summary = {}
    board = ctx["board"]
    inside = None
    if board.get("outline"):
        inside = sh.Polygon(board["outline"], board.get("cutouts", ()))
        if not inside.is_valid or inside.is_empty or inside.area <= 0:
            raise ValueError("设计板框无效，无法核验开窗是否越过板边")
        sh.prepare(inside)
    for side in ("T", "B"):
        mask = [w["poly"] for w in by_face[side, "mask"]]
        tree = sh.STRtree(mask)
        for w in by_face[side, "paste"]:
            shape = w["poly"]
            js = tree.query(shape, predicate="intersects")
            base = mask[js[0]] if len(js) == 1 else sh.union_all([mask[j] for j in js])
            entry = _difference(w, base, "paste_outside_mask")
            if entry:
                rows.append(entry)
    if inside is not None:
        for w in windows:
            entry = _difference(w, inside, w["kind"] + "_outside_outline")
            if entry:
                rows.append(entry)
    for key, label in (("paste_outside_mask", "膏窗越过同面阻焊开口"),
                       ("mask_outside_outline", "阻焊开口越过设计板框"),
                       ("paste_outside_outline", "膏窗越过设计板框")):
        observed = [e for e in rows if e["comparison"] == key and e["exceeds_guard"]]
        applicable = inside is not None or key == "paste_outside_mask"
        summary[key + "_windows"] = len(observed) if applicable else None
        summary[key + "_mm2_sum"] = sum((e["area_mm2"] for e in observed), 0.) if applicable else None
        if observed:
            n = len(observed)
            denom = len([w for w in windows if w["kind"] == observed[0]["kind"]])
            findings.append(dict(code=key.upper(), count=n, checked=denom,
                message=f"{label} {n}/{denom} 窗，逐窗超出面积合计 {summary[key + '_mm2_sum']:.8g} mm²",
                risk="超印、切边或边缘露铜，局部设计可能刻意外扩",
                unverified="仅比对实导开窗和设计边界，尚未核实包边、工艺补偿、钢网与裁切"))
    return dict(status="warn" if findings else "pass", summary=summary, findings=findings,
                raw=rows, numerical_guard_mm=REGISTRATION_MM, outline_source="plan" if inside is not None else None)
