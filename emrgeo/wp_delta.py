"""Compare a verified parent pair using freshly decoded physical layers, in mm."""
from collections import Counter, defaultdict
from hashlib import sha256
from io import BytesIO
from pathlib import Path

import shapely as sh

from wp_contract import AUX, PARENTS, pads
from .assembly import artwork, inventory
from .evidence import require
from .metal.image import as_polygon


def _images(ctx):
    board, cam = ctx["board"], ctx["cam"]
    snapshot = Path(ctx["archive"]).read_bytes()
    require(sha256(snapshot).hexdigest() == ctx["archive_sha256"] == cam["archive_sha256"],
            "比较前制造包摘要变化")
    surfaces = defaultdict(list)
    for row in [*cam["fills"], *cam["unassigned_fills"]]:
        surfaces[f"copper_L{row['layer']}"].append(as_polygon(row))
    windows, ink = artwork.read(BytesIO(snapshot), board["layers"], {1})
    lands, states = inventory.catalog(board, ctx["profile"]["assembly"])
    inventory.assign(windows, lands, states)
    paste = Counter()
    for w in windows:
        surfaces[w["kind"] + "_" + w["side"]].append(w["poly"])
        if w["kind"] == "paste":
            uid = w["pads"][0] if len(w["pads"]) == 1 else "?"
            paste[uid, w["side"], sh.to_wkb(sh.normalize(w["poly"]))] += 1
    for side in ("T", "B"):
        surfaces["silk_" + side] = [row["poly"] for row in ink[side]]
    holes = Counter((d["plated"], d["d"], *sorted((tuple(d["a"]), tuple(d["b"]))),
                     d["lo"], d["hi"], d["net"]) for d in cam["drills"])
    return surfaces, paste, holes


def _surface(before, after):
    a, b = sh.union_all(before), sh.union_all(after)
    # Counters also catch a repeated identical plotting operation.
    def primitives(rows):
        return Counter(sh.to_wkb(sh.normalize(g)) for g in rows)
    return dict(before_mm2=a.area, after_mm2=b.area, xor_mm2=a.symmetric_difference(b).area,
                before_count=len(before), after_count=len(after),
                same_operations=primitives(before) == primitives(after), same_area_shape=a.equals(b))


def _pads(a, b):
    """Keep geometric shifts separate from net changes and corrected population."""
    def rows(board):
        return {p["uid"]: p for part in board["components"] for p in part["pads"]}
    old, new = rows(a), rows(b)
    modified = {}
    for key in sorted(old.keys() & new.keys()):
        p, q = old[key], new[key]
        delta = {k: [p[k], q[k]] for k in ("x", "y", "angle", "w", "h", "shape", "net", "layers",
                                         "drill_w", "drill_h", "mask_expansion_mm", "paste",
                                         "paste_expansion_mm") if p[k] != q[k]}
        if delta:
            modified[key] = delta
    return dict(added=sorted(new.keys()-old.keys()), removed=sorted(old.keys()-new.keys()), updated=modified)


def _owners(rows):
    return sorted(uid for uid, side, geom in rows.elements())


def _axes(board):
    return Counter((t["net"], t["layer"], t["w"], *sorted([tuple(t["a"]), tuple(t["b"])]))
                   for t in board["tracks"])


def compare_images(previous, current):
    a, b = previous["board"], current["board"]
    left, right = previous["spec"]["revision"], current["spec"]["revision"]
    require(PARENTS.get(right) == left, "工作灯比较需要相邻父子版")
    old, pastes_a, drills_a = _images(previous)
    new, pastes_b, drills_b = _images(current)
    layers = {key: _surface(old[key], new[key]) for key in (
        "copper_L1", "copper_L2", "mask_T", "mask_B", "silk_T", "silk_B", "paste_T", "paste_B")}
    removed, added = _owners(pastes_a - pastes_b), _owners(pastes_b - pastes_a)
    delta = _pads(a, b)
    issues = []
    def fail(condition, code, message, **data):
        if not condition:
            issues.append(dict(code=code, message=message, **data))
    if left == "WM":
        for name, layer in layers.items():
            if name == "paste_T":
                continue
            fail(layer["same_area_shape"] and layer["same_operations"], "WP_LAYER_DRIFT",
                 "减装版顶膏之外的制造几何变化", layer=name, **layer)
        fail(_axes(a) == _axes(b), "WP_TRACK_DRIFT", "减装版线网、宽度或位置变化")
        fail(drills_a == drills_b, "WP_DRILL_DRIFT", "减装版孔槽、跨层、镀性或网络变化")
        expected = sorted(k for k in pads("WD") if k.split(".")[0] in AUX)
        fail(removed == expected and not added, "WP_PASTE_DELTA", "应仅撤右路七个顶膏窗",
             expected_removed=expected, actual_removed=removed, actual_added=added)
        fail(not delta["added"] and not delta["removed"] and sorted(delta["updated"]) == expected
             and all(set(values) == {"paste"} and values["paste"] == [True, False]
                     for values in delta["updated"].values()), "WP_PAD_DRIFT",
             "减装版应只撤三件实装，保留每个焊盘的铜、孔、网与阻焊")
    elif left == "WPT":
        expected = sorted(k for k in pads("WM") if k.split(".")[0] in AUX)
        fail(added == expected and not removed, "WP_PASTE_DELTA",
             "双路版应仅新增右路七个顶膏窗", expected_added=expected,
             actual_removed=removed, actual_added=added)
        changed = delta["updated"]
        fail(delta["added"] == expected and not delta["removed"]
             and set(changed) == {"U1.8", *(f"J2.{i}" for i in range(1, 6))}
             and changed["U1.8"] == {"net": ["NC/U1.8", "AUX"]}
             and all(set(changed[f"J2.{i}"]) == {"x"} and
                     abs(changed[f"J2.{i}"]["x"][1] - changed[f"J2.{i}"]["x"][0] - 2.54) <= 1e-12
                     for i in range(1, 6)), "WP_PAD_DRIFT", "增路版的焊盘、网络或五针平移变化超出约定")
    return dict(layers=layers, pads=delta, paste_removed=removed, paste_added=added,
                drills=dict(same=drills_a == drills_b, added=sum((drills_b-drills_a).values()),
                            removed=sum((drills_a-drills_b).values())),
                same_track_geometry=_axes(a) == _axes(b),
                basis="同版扣钻后双层实铜、钻表、阻焊、膏层与丝印图形。逐盘意图另列。"), issues
