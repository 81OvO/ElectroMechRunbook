"""Offline, mm. Screen same-layer axes, post-drill copper and round apertures.

Model order identifies design objects. Image IDs are per-layer Track / Via
ordinals from the plot parser. No stored pass/fail values are consulted here.
"""
from collections import defaultdict
from decimal import Decimal
import math

import numpy as np
import shapely as sh

_EPS = 1e-11  # Floating-point noise in mm, not a design or process allowance.
_NEAR = 20e-6
_ANGLE = 0.01
_DEFAULT_MARGIN = 0.005


def _positive(x, label):
    if isinstance(x, bool) or not isinstance(x, (float, int)) or not math.isfinite(x) or x <= 0:
        raise ValueError(f"Invalid {label} {x!r}")
    return float(x)


class _Rules:
    """Conservative PCB-local selectors. Report measured gaps, never waive DRC."""
    def __init__(self, ctx):
        rules = ctx["board"].get("rules", {})
        self.base = _positive(rules["clearance"], "rules.clearance") if "clearance" in rules else None
        self.per_net = {}
        self.scoped = {}
        self.via = rules.get("mdViaViaSameLayer")
        if self.via is not None:
            self.via = _positive(self.via, "mdViaViaSameLayer")
        for rule in rules.get("exceptions", []):
            if "clearance" not in rule:
                continue
            gap = _positive(rule["clearance"], "exception clearance")
            names = rule.get("nets") or [rule.get("net")]
            if not isinstance(names, list) or not all(isinstance(n, str) and n for n in names):
                raise ValueError(f"Invalid clearance selector {names!r}")
            scope = rule.get("clearance_scope")
            if scope not in (None, "same class"):
                raise ValueError(f"Unsupported clearance scope {scope!r}")
            group = (rule.get("netclass") or rule.get("name") or frozenset(names)) if scope else None
            for n in names:
                if self.per_net.setdefault(n, gap) != gap or self.scoped.setdefault(n, group) != group:
                    raise ValueError(f"Conflicting clearance selectors on {n}")
        self.maximum = max([self.base or 0, *self.per_net.values()])
        cfg = ctx.get("profile", {}).get("metal", {})
        self.margin = _positive(cfg.get("narrow_margin_mm", _DEFAULT_MARGIN), "narrow_margin_mm")

    def gap(self, a, b):
        u, v = self.per_net.get(a, self.base), self.per_net.get(b, self.base)
        return None if u is None or v is None else max(u, v)

    def source_gap(self, a, b):
        """Respect explicitly signed same-class limits in a separate column."""
        if self.scoped.get(a) == self.scoped.get(b):
            return self.gap(a, b)
        return self.gap(None if self.scoped.get(a) else a, None if self.scoped.get(b) else b)

    def within_band(self, distance, a, b):
        return distance <= max(self.gap(a, b) or 0, self.source_gap(a, b) or 0) + self.margin + _EPS


def _layers(rows):
    out = defaultdict(list)
    for row in rows:
        out[row["layer"]].append(row)
    return out


def _model(board):
    segments = [dict(q, id=i, model_id=f"t{i}") for i, q in enumerate(board["tracks"])]
    flashes = []
    for i, q in enumerate(board["vias"]):
        for layer in range(q.get("lo", 1), q.get("hi", board["layers"]) + 1):
            flashes.append(dict(q, layer=layer, id=i, model_id=f"v{i}"))
    return segments, flashes


def _axes(rows):
    coords = np.asarray([[q["a"], q["b"]] for q in rows], dtype=float)
    if coords.shape != (len(rows), 2, 2) or not np.isfinite(coords).all():
        raise ValueError("Expected finite XY line endpoints")
    if np.any((coords[:, 0] == coords[:, 1]).all(axis=1)):
        raise ValueError("Zero-length Track cannot be screened for axis overlap")
    for q in rows:
        _positive(q["w"], "track width")
    return sh.linestrings(coords)


def _projection(p, q):
    """Unsigned lateral deviation is convex along the common projected interval."""
    a, b, c, d = (complex(*pt) for pt in (p["a"], p["b"], q["a"], q["b"]))
    length = abs(b - a)
    rotation = (b - a).conjugate() / length
    sine = abs(((d - c) * rotation).imag) / abs(d - c)
    if sine > _ANGLE + _EPS:
        return None
    left, right = sorted(((c - a) * rotation, (d - a) * rotation), key=lambda z: z.real)
    lo, hi = max(0.0, left.real), min(length, right.real)
    common = hi - lo
    if common <= _EPS:
        return None
    slope = (right.imag - left.imag) / (right.real - left.real)
    offsets = [left.imag + (x - left.real) * slope for x in (lo, hi)]
    max_offset = max(map(abs, offsets))
    exact = max_offset <= _EPS and sine <= _EPS
    if not exact and (common <= _NEAR + _EPS or max_offset > _NEAR + _EPS):
        return None
    pair = (p, q)
    return dict(kind="exact" if exact else "near", layer=p["layer"],
                ids=[t["id"] for t in pair], model_ids=[t.get("model_id") for t in pair],
                nets=[t.get("net") for t in pair], widths_mm=[t["w"] for t in pair],
                segments=[[t["a"], t["b"]] for t in pair], angle_sine=sine,
                common_mm=common, offsets_mm=offsets, max_offset_mm=max_offset)


def _overlaps(tracks):
    hits = []
    for _, rows in sorted(_layers(tracks).items()):
        axes = _axes(rows)
        i, j = sh.STRtree(axes).query(axes, predicate="dwithin", distance=_NEAR + _EPS)
        for a, b in sorted(zip(i[i < j], j[i < j])):
            hit = _projection(rows[a], rows[b])
            if hit:
                hits.append(hit)
    return hits


def _axis_diagnostics(plan, image):
    details = {"plan": _overlaps(plan), "cam": _overlaps(image)}
    # Matched plan and plot observations represent the same physical pair.
    # Ambiguous/unmatched image ordinals stay separate, with both observations retained.
    unique = {}
    for source, rows in details.items():
        for row in rows:
            known = all(row["model_ids"]) and len(set(row["model_ids"])) == 2
            key = (row["layer"], *sorted(row["model_ids"])) if known else (
                source, row["layer"], *sorted(map(str, row["ids"])))
            if key not in unique or row["kind"] == "exact":
                unique[key] = row["kind"]
    exact = sum(kind == "exact" for kind in unique.values())
    summary = dict(plan_overlaps=len(details["plan"]), cam_overlaps=len(details["cam"]),
                   overlaps=len(unique), exact_overlaps=exact, near_overlaps=len(unique) - exact,
                   plan_tracks=len(plan), cam_tracks=len(image))
    details.update(max_offset_mm=_NEAR, near_common_gt_mm=_NEAR, max_angle_sine=_ANGLE)
    return summary, details


def _gap_values(distance, rule, scoped):
    return dict(clearance_mm=distance, rule_mm=rule,
                margin_mm=None if rule is None else distance - rule, scope_rule_mm=scoped,
                scope_margin_mm=None if scoped is None else distance - scoped)


def _orthogonal(via, trace):
    """Decimal check for projections on horizontal / vertical centre lines."""
    for i in (0, 1):
        center = via["x"], via["y"]
        a, b = trace["a"], trace["b"]
        if a[i] != b[i] or not min(a[1-i], b[1-i]) <= center[1-i] <= max(a[1-i], b[1-i]):
            continue
        c, x, d, w = map(lambda z: Decimal(str(z)), (center[i], a[i], via["d"], trace["w"]))
        return str(abs(c - x) - (d + w) / 2)
    return None


def _apertures(tracks, vias, rules):
    """Supplementary precise gap of circular Via and straight round Track tools."""
    vt, vv = [], []
    by_layer = _layers(tracks)
    for layer, flashes in sorted(_layers(vias).items()):
        pts = sh.points([[f["x"], f["y"]] for f in flashes])
        if not np.isfinite(sh.get_coordinates(pts)).all():
            raise ValueError("Non-finite Via center")
        radii = np.array([_positive(f["d"], "Via diameter") * 0.5 for f in flashes])
        rows = by_layer.get(layer, [])
        if rows:
            lines = _axes(rows)
            widths = np.asarray([t["w"] for t in rows])
            radius = rules.maximum + rules.margin + radii + max(widths) * 0.5 + _EPS
            ii, jj = sh.STRtree(lines).query(pts, predicate="dwithin", distance=radius)
            gaps = sh.distance(pts[ii], lines[jj]) - radii[ii] - widths[jj] * 0.5
            for i, j, gap in zip(ii, jj, gaps):
                v, t = flashes[i], rows[j]
                a, b = v.get("net"), t.get("net")
                if not a or not b or a == b:
                    continue
                if not rules.within_band(gap, a, b):
                    continue
                exact = _orthogonal(v, t)
                need = rules.gap(a, b)
                end = list(sh.shortest_line(pts[i], lines[j]).coords[-1])
                vt.append(dict(layer=layer, via=v.get("model_id"), track=t.get("model_id"),
                               ids=[v["id"], t["id"]], nets=[a, b],
                               center=[v["x"], v["y"]], axis_foot=end, diameter_mm=v["d"],
                               segment=[t["a"], t["b"]], width_mm=t["w"], exact_mm=exact,
                               **_gap_values(float(exact if exact is not None else gap),
                                             need, rules.source_gap(a, b))))
        if rules.via is None:
            continue
        radius = rules.via + rules.margin + radii + max(radii) + _EPS
        ii, jj = sh.STRtree(pts).query(pts, predicate="dwithin", distance=radius)
        for i, j in zip(ii[ii < jj], jj[ii < jj]):
            p, q = flashes[i], flashes[j]
            if not p.get("net") or not q.get("net") or p["net"] == q["net"]:
                continue
            gap = float(pts[i].distance(pts[j]) - radii[i] - radii[j])
            if gap <= rules.via + rules.margin + _EPS:
                vv.append(dict(layer=layer, vias=[p.get("model_id"), q.get("model_id")],
                               ids=[p["id"], q["id"]], nets=[p["net"], q["net"]],
                               centers=[[k["x"], k["y"]] for k in (p, q)],
                               **_gap_values(gap, rules.via, rules.via)))
    for table in (vt, vv):
        table.sort(key=lambda x: (x["clearance_mm"], x["layer"], str(x["ids"])))
    return vt, vv


def _blocks(polys):
    """Index consecutive boundary edges, including all interiors. No simplification."""
    rings, owners = sh.get_rings(polys, return_index=True)
    count = sh.get_num_coordinates(rings)
    end = np.cumsum(count)
    n = 16  # Batch size in edges, affects cost but never tolerance.
    per_ring = (count + n - 2) // n
    which = np.repeat(np.arange(len(rings)), per_ring)
    index = np.arange(len(which)) - (np.cumsum(per_ring) - per_ring)[which]
    starts = (end - count)[which] + index * n
    # Repeat each final endpoint to pad its last block. Never span two rings.
    positions = np.minimum(starts[:, None] + np.arange(n + 1), end[which, None] - 1)
    return sh.linestrings(sh.get_coordinates(rings)[positions]), owners[which]


def _candidate_pairs(polys, names, radius):
    """Exact polygon-pair witnesses within radius, plus complete containment."""
    blocks, owners = _blocks(polys)
    search = sh.STRtree(blocks)
    xmin, ymin, xmax, ymax = sh.bounds(blocks).T
    ann = np.asarray(names, dtype=object)
    best = {}
    step = 1024
    for start in range(0, len(blocks), step):
        s = slice(start, start + step)
        windows = sh.box(xmin[s] - radius, ymin[s] - radius, xmax[s] + radius, ymax[s] + radius)
        u, v = search.query(windows)
        u += start
        i, j = owners[u], owners[v]
        use = (i < j) & ((ann[i] != ann[j]) | (ann[i] == ""))
        u, v = u[use], v[use]
        if not len(u):
            continue
        d = sh.distance(blocks[u], blocks[v])
        # Pick the shortest pair of boundary blocks per piece pair.
        valid = np.flatnonzero(d <= radius)
        order = valid[np.lexsort((d[valid], owners[v[valid]], owners[u[valid]]))]
        i, j = owners[u[order]], owners[v[order]]
        leaders = (np.diff(i, prepend=-1) != 0) | (np.diff(j, prepend=-1) != 0)
        for idx in order[leaders]:
            key = (int(owners[u[idx]]), int(owners[v[idx]]))
            if key not in best or best[key][0] > d[idx]:
                best[key] = (float(d[idx]), blocks[u[idx]], blocks[v[idx]])
    # Overlapping boundaries already yield a zero. Without a crossing, overlap
    # requires one exterior ring inside the other polygon, not merely its hull.
    pts = sh.get_point(sh.get_exterior_ring(polys), 0)
    inside, surrounds = sh.STRtree(polys).query(pts, predicate="within")
    for i, j in zip(inside, surrounds):
        if i != j and (not names[i] or names[i] != names[j]):
            best[tuple(sorted((int(i), int(j))))] = (0.0, pts[i], pts[i])
    return best


def _witness(rows, pair, hit, rules):
    i, j = pair
    distance, a, b = hit
    names = [rows[k]["net"] or "" for k in pair]
    return dict(layer=rows[i]["layer"], pieces=[rows[k]["id"] for k in pair],
                nets=names, xy_mm=[list(p) for p in sh.shortest_line(a, b).coords],
                **_gap_values(distance, rules.gap(*names), rules.source_gap(*names)))


def _tie_clips(rows, ties, candidates, rules):
    """Clip only validated common seams, and only for that specific pair."""
    clips = defaultdict(list)
    details = []
    for tie in ties:
        if not all(tie.get(k) is True for k in ("split", "local_connected", "isolated_after_cut")):
            continue
        seam = sh.LineString(tie["cut"])
        target = set(tie["nets"])
        for pair, (d, _, _) in candidates.items():
            if d > _EPS or {rows[i]["net"] for i in pair} != target:
                continue
            x, y = (rows[k]["geom"] for k in pair)
            common = x.intersection(y)
            if common.length <= _EPS or common.area > _EPS or not seam.buffer(1e-8).covers(common):
                continue
            radius = rules.gap(*tie["nets"]) or rules.margin
            clips[pair].append(seam.buffer(radius, quad_segs=32))
            details.append(dict(site=tie["site"], layer=tie["layer"], nets=tie["nets"],
                                pieces=[rows[k]["id"] for k in pair], cut=tie["cut"],
                                local_radius_mm=radius, raw_clearance_mm=d))
    computed = {}
    for pair, masks in clips.items():
        clip = sh.union_all(masks)
        a, b = (rows[k]["geom"].difference(clip) for k in pair)
        computed[pair] = None if a.is_empty or b.is_empty else (a.distance(b), a, b)
    return computed, details


def _same_root(roots, i, j):
    # A mixed-net short has no single name, but the independently checked
    # connectivity graph still identifies its island. Zero is a valid root.
    return roots is not None and roots[i] is not None and roots[i] == roots[j]


def _sparse_min(polys, names, skip, anonymous, roots=None):
    """When no close pairs exist, find the true minimum beyond the warning band.

    Walk candidate pairs in increasing envelope distance. Lower bounds remove
    all remaining pairs once one real witness is closer. Evaluate row by row
    so memory stays linear even on a sparse grid of many disconnected pads.
    """
    lo, bottom, hi, top = sh.bounds(polys).T
    ids = np.asarray(names, dtype=object)
    best = math.inf
    result = None
    for i in range(len(polys) - 1):
        if not names[i] and not anonymous:
            continue
        nxt = slice(i + 1, None)
        dx = np.maximum(np.maximum(lo[nxt] - hi[i], lo[i] - hi[nxt]), 0)
        dy = np.maximum(np.maximum(bottom[nxt] - top[i], bottom[i] - top[nxt]), 0)
        lower = np.hypot(dx, dy)
        valid = (ids[nxt] == "") | (names[i] == "") if anonymous else (
            (ids[nxt] != "") & (ids[nxt] != names[i]))
        choices = np.flatnonzero(valid & (lower < best))
        for n in choices[np.argsort(lower[choices])]:
            if lower[n] >= best:
                break
            j = int(n + i + 1)
            if (i, j) in skip or (anonymous and _same_root(roots, i, j)):
                continue
            d = polys[i].distance(polys[j])
            if d < best:
                result = ((i, j), (d, polys[i], polys[j]))
                best = d
    return result


def _clearance(pieces, ties, rules):
    near, unnamed_near, sites, layers = [], [], [], []
    ties_on = _layers(ties)
    radius = rules.maximum + rules.margin + _EPS
    for layer, rows in sorted(_layers(pieces).items()):
        names = [row["net"] or "" for row in rows]
        roots = [row.get("root") for row in rows]
        if len(rows) < 2 or (len(set(names)) == 1 and names[0]):
            continue
        polys = np.asarray([row["geom"] for row in rows], dtype=object)
        if np.any(sh.get_type_id(polys) != 3) or sh.is_empty(polys).any():
            raise ValueError("Expected non-empty post-drill Polygon pieces")
        candidates = _candidate_pairs(polys, names, radius)
        clips, detail = _tie_clips(rows, ties_on.get(layer, []), candidates, rules)
        sites.extend(detail)
        named, anonymous, raw = [], [], []
        for pair, data in candidates.items():
            i, j = pair
            if not names[i] or not names[j]:
                if not _same_root(roots, i, j):
                    anonymous.append((pair, data))
                continue
            raw.append((pair, data))
            if pair not in clips:
                named.append((pair, data))
        # Out-of-band masked distances must compete with all other distances.
        for comparisons, unnamed in ((named, False), (anonymous, True)):
            if comparisons or (unnamed and "" not in names) or (
                    not unnamed and len(set(names) - {""}) < 2):
                continue
            hit = _sparse_min(polys, names, clips, unnamed, roots)
            if hit is not None:
                comparisons.append(hit)
                if not unnamed:
                    raw.append(hit)
        named.extend((pair, hit) for pair, hit in clips.items() if hit is not None)
        def closest(measures):
            if not measures:
                return None
            pair, data = min(measures, key=lambda hit: (hit[1][0], hit[0]))
            return _witness(rows, pair, data, rules)
        layers.append(dict(layer=layer, minimum=closest(named), raw_minimum=closest(raw),
                           anonymous_minimum=closest(anonymous)))
        for measures, table in ((named, near), (anonymous, unnamed_near)):
            for pair, hit in measures:
                if rules.within_band(hit[0], *(names[k] for k in pair)):
                    table.append(_witness(rows, pair, hit, rules))
    def nearest(key):
        return min((row[key] for row in layers if row[key] is not None),
                   key=lambda x: x["clearance_mm"], default=None)
    for table in (near, unnamed_near):
        table.sort(key=lambda x: (x["clearance_mm"], x["layer"], str(x["pieces"])))
    return dict(minimum=nearest("minimum"), raw_minimum=nearest("raw_minimum"),
                anonymous_minimum=nearest("anonymous_minimum"), layer_minima=layers,
                near=near, anonymous_near=unnamed_near, tie_sites=sites,
                warning_margin_mm=rules.margin, default_clearance_mm=rules.base,
                pair_rule="rule_mm uses the larger of both net selectors (default for an unnamed "
                          "island). scope_rule_mm also enforces source same-class conditions. "
                          "Both are geometric screens. The CLI DRC remains authoritative.",
                geometry="Euclidean, post-drill polygon boundaries including holes. Only the "
                         "validated cut's local buffer on its two contacting pieces is set aside. "
                         "Raw contact, clip radius and all other pairs are retained.")


def run(ctx, tracks, pieces, ties, flashes=None):
    """Calculate axes twice and physical spacing from post-drill polygons only."""
    board = ctx["board"]
    rules = _Rules(ctx)
    plan, model_vias = _model(board)
    summary, axes = _axis_diagnostics(plan, tracks)
    clearance = _clearance(pieces, ties, rules)
    vt_model, vv_model = _apertures(plan, model_vias, rules)
    vt_cam, vv_cam = _apertures(tracks, flashes or [], rules)
    def value(k):
        item = clearance[k]
        return None if item is None else item["clearance_mm"]
    close = clearance["near"]
    below = [q for q in close if q["margin_mm"] is not None and q["margin_mm"] < -_EPS]
    contacts = [q for q in close if q["clearance_mm"] <= _EPS]
    narrow = [q for q in close if q["margin_mm"] is not None and -_EPS <= q["margin_mm"] <= rules.margin + _EPS]
    scoped_below = [q for q in close if q["scope_margin_mm"] is not None and q["scope_margin_mm"] < -_EPS]
    scoped_narrow = [q for q in close if q["scope_margin_mm"] is not None
                     and -_EPS <= q["scope_margin_mm"] <= rules.margin + _EPS]
    summary.update(min_clearance_mm=value("minimum"), raw_min_clearance_mm=value("raw_minimum"),
                   min_anonymous_clearance_mm=value("anonymous_minimum"),
                   clearance_below=len(below), clearance_narrow=len(narrow),
                   scope_below=len(scoped_below), scope_narrow=len(scoped_narrow),
                   anonymous_near=len(clearance["anonymous_near"]), clearance_contacts=len(contacts),
                   via_track_narrow=len(vt_cam), via_via_narrow=len(vv_cam))
    findings = []
    def issue(code, message, rows, table):
        if rows:
            findings.append(dict(code=code, message=message, count=len(rows), sample=rows[0],
                                 detail=table))
    for kind, code, message in (
            ("exact", "METAL_TRACK_OVERLAP", "同层走线轴有正长度重合，需排查重复布线。"),
            ("near", "METAL_TRACK_NEAR", "同层走线近共线，公共投影超过 20 nm，投影两端横移均不超过 20 nm。")):
        for source in ("plan", "cam"):
            issue(code, message, [q for q in axes[source] if q["kind"] == kind],
                  "axes." + source)
    issue("METAL_CLEARANCE_CONTACT", "局部搭接区外异网扣钻铜片相接，须核对网络归属与短路。",
          contacts, "clearance.near")
    issue("METAL_CLEARANCE_BELOW", "异网扣钻铜距低于两网较严的名义选择值，须对照原始严格报项和图元精度。",
          below, "clearance.near")
    issue("METAL_CLEARANCE_SCOPE", "按原设计的同类限定，另有间距进入诊断带，需区分原始严格报项。",
          [q for q in scoped_below + scoped_narrow if q["margin_mm"] is None
           or q["margin_mm"] > rules.margin + _EPS], "clearance.near")
    issue("METAL_CLEARANCE_NARROW",
          f"异网铜距名义余量在 {rules.margin:g} mm 以内，实际蚀刻和定位余量未证。",
          narrow, "clearance.near")
    issue("METAL_ANONYMOUS_NEAR", "无网名铜岛接近其他铜片，无法据此判断网间短路。",
          clearance["anonymous_near"], "clearance.anonymous_near")
    issue("METAL_VIA_TRACK", "实导过孔圆盘与直线走线按孔径图元解析的名义余量偏小，须结合扣钻与裁切结果核对。",
          vt_cam, "via_track.cam")
    issue("METAL_VIA_VIA", "异网过孔圆盘的实导间距接近或低于同层孔盘专用选值。",
          vv_cam, "via_via.cam")
    unknown = []
    if rules.base is None:
        unknown.append("缺省铜距规则缺失，仅报告几何。")
    if not pieces:
        unknown.append("缺少扣钻实铜，无法核查铜距。")
    if model_vias and not flashes:
        unknown.append("未收到实导过孔圆盘，未作实导过孔与走线的孔径复算。")
    if plan and not tracks:
        unknown.append("未收到实导 Track，未核实导轴线。")
    for reason in unknown:
        findings.append(dict(code="METAL_PRECISION_INCOMPLETE", message=reason))
    status = ("fail" if contacts or summary["exact_overlaps"] else
              "unknown" if unknown else "warn" if findings else "pass")
    return dict(status=status, summary=summary, findings=findings, axes=axes, clearance=clearance,
                via_track=dict(plan=vt_model, cam=vt_cam),
                via_via=dict(plan=vv_model, cam=vv_cam, rule_mm=rules.via),
                aperture_scope="Round via flashes and straight round strokes on different named nets. "
                               "Signed nominal gap before drilling/clear operations. "
                               "No dimensional tolerances assumed. Each listed pair is within the "
                               "diagnostic warning margin of at least one applicable selector.")
