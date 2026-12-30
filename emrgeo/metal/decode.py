"""Read actual EasyEDA Pro copper plots and through-drill files in millimetres.

Only manufacturing operations produce geometry. Design coordinates label
observations and check correspondence, never supply missing copper or a bore.
"""
from collections import Counter, defaultdict
import math
import re
from zipfile import ZipFile

import numpy as np
import shapely as sh
from shapely.affinity import translate

_GRID = 100_000
_HALF = .5 / _GRID + 1e-11
_SAG = .00005
_MM = r"-?\d+(?:\.\d+)?"
_XY = re.compile(r"(?:G01)?X(-?\d{1,9})Y(-?\d{1,9})D0([123])\*")
_DRILL = re.compile(r"X(-?\d+\.\d+)Y(-?\d+\.\d+)(?:G85X(-?\d+\.\d+)Y(-?\d+\.\d+))?")
_REGION = re.compile(r"(?m)^[ \t]*G36\*\s*((?:G01X-?\d{1,9}Y-?\d{1,9}D0[12]\*\s*)+)G37\*[ \t]*\r?$")
_ROUND = ("1,1,$1,$2,$3*1,1,$1,$4,$5*1,1,$1,0-$2,0-$3*1,1,$1,0-$4,0-$5*"
          "20,1,$1,$2,$3,$4,$5,0*20,1,$1,$4,$5,0-$2,0-$3,0*"
          "20,1,$1,0-$2,0-$3,0-$4,0-$5,0*20,1,$1,0-$4,0-$5,$2,$3,0*"
          "4,1,4,$2,$3,$4,$5,0-$2,0-$3,0-$4,0-$5,$2,$3,0")


def _check(ok, message):
    if not ok:
        raise ValueError("metal.decode: " + message)


def _tick(pt):
    return tuple(round(v * _GRID) for v in pt)


def _tick_choices(point):
    """Both lattice neighbours are legal at an exact half-grid midpoint."""
    x, y = _tick(point)
    return [(x+i, y+j) for i in (-1, 0, 1) for j in (-1, 0, 1)
            if _close(point, ((x+i) / _GRID, (y+j) / _GRID))]


def _axis(a, b):
    """Lattice line identity for noncoincident lexicographically ordered endpoints."""
    dx, dy = b[0]-a[0], b[1]-a[1]
    scale = math.gcd(dx, dy)
    dx, dy = dx // scale, dy // scale
    return dx, dy, a[0]*dy - a[1]*dx


def _close(a, b):
    return max(abs(a[0] - b[0]), abs(a[1] - b[1])) <= _HALF


def _arc(d):
    _check(.000001 <= d < 1000, f"invalid diameter {d}")
    return max(8, math.ceil(math.pi / (4 * math.acos(max(-1., 1. - 2 * _SAG / d)))))


def _stroke(a, b, d):
    axis = sh.Point(a) if a == b else sh.LineString([a, b])
    return sh.buffer(axis, d / 2, quad_segs=_arc(d))


def _aperture(name, values, macros):
    if name == "C" and len(values) == 1:
        return _stroke((0, 0), (0, 0), values[0])
    if name in ("R", "O") and len(values) == 2:
        w, h = values
        _check(0 < min(values) <= max(values) < 1000, "invalid flash width")
        if name == "R":
            return sh.box(-w / 2, -h / 2, w / 2, h / 2)
        dx, dy = max(0., w - h) / 2, max(0., h - w) / 2
        return _stroke((-dx, -dy), (dx, dy), min(w, h))
    body = macros.get(name, "")
    if body == _ROUND and len(values) == 5:
        d, x, y, u, v = values
        core = sh.Polygon([(x, y), (u, v), (-x, -y), (-u, -v)])
        _check(core.is_valid and core.area > 0, "bad roundrect coordinates")
        return sh.buffer(core, d / 2, quad_segs=_arc(d))
    if body.startswith("4,1,") and not values:
        fields = body.split(",")
        _check(len(fields) >= 12 and fields[2].isdigit() and
               len(fields) == 2 * int(fields[2]) + 6 and fields[-1] == "0" and
               all(re.fullmatch(_MM, t) for t in fields[3:-1]), "bad polygon macro")
        pts = np.asarray(fields[3:-1], dtype=float).reshape((-1, 2))
        _check(np.array_equal(pts[0], pts[-1]), "open polygon macro")
        shape = sh.Polygon(pts)
        _check(shape.is_valid and shape.area > 0, "invalid polygon macro")
        return shape
    raise ValueError(f"metal.decode: unsupported aperture {name} {values}")


def _bores(data, name, plated):
    lines = [v.strip() for v in data.splitlines() if v.strip()]
    kind = "PLATED" if plated else "NON_PLATED"
    label = name.rsplit(".", 1)[0].removeprefix("Drill_")
    _check([v for v in lines if v.startswith(";TYPE=")] == [f";TYPE={kind}"]
           and [v for v in lines if v.startswith(";Layer:")] == [f";Layer: {label}"],
           f"plating/span header {name}")
    lines = [v for v in lines if not v.startswith(";")]
    _check(lines[:2] == ["M48", "METRIC,LZ,0000.00000"] and lines[-1:] == ["M30"]
           and lines.count("%") == 1, f"bad metric drill header/trailer {name}")
    split = lines.index("%")
    tools = {}
    for line in lines[2:split]:
        m = re.fullmatch(r"T(\d+)C(\d+\.\d+)", line)
        _check(m and m[1] not in tools and 0 < float(m[2]) < 1000, "bad drill tool " + line)
        tools[m[1]] = m[2]
    _check(lines[split + 1:split + 3] == ["G05", "G90"], "expected absolute drill coordinates")
    tool = None
    for line in lines[split + 3:-1]:
        if line.startswith("T"):
            tool = tools.get(line[1:])
            _check(tool, "undefined drill tool " + line)
            continue
        m = _DRILL.fullmatch(line)
        _check(m and tool is not None, f"unsupported drill in {name}: {line[:120]}")
        a = [float(m[1]), float(m[2])]
        b = [float(m[3]), float(m[4])] if m[3] else list(a)
        _check(all(math.isfinite(x) and abs(x) < 10000 for x in a + b), "invalid drill location")
        row = dict(a=a, b=b, xy=[(x + y) / 2 for x, y in zip(a, b)], d=float(tool), plated=plated)
        if not plated:
            # Retain metric literals for strict comparisons at a nominal radial limit.
            row["npth_source"] = (m[1], m[2], tool, m[3] is not None)
        yield row


def _slot_matches(pad, bore):
    d = pad["drill"]
    w, h = pad.get("drill_w", d), pad.get("drill_h", d)
    if abs(min(w, h) - bore["d"]) > _HALF or abs(d - bore["d"]) > _HALF:
        return False
    angle = math.radians(pad.get("angle", 0) + (90 if h > w else 0))
    r = abs(w - h) / 2
    x, y = pad["x"], pad["y"]
    dx, dy = r * math.cos(angle), r * math.sin(angle)
    return any(_close((x - dx, y - dy), a) and _close((x + dx, y + dy), b)
               for a, b in [(bore["a"], bore["b"]), (bore["b"], bore["a"])])


def _nearby(by_point, point):
    x, y = _tick(point)
    for dx in (0, 1, -1):
        for dy in (0, 1, -1):
            for row in by_point.get((x + dx, y + dy), ()):
                if _close(point, (row["x"], row["y"])):
                    yield row


def _drills(z, board, pads):
    depth = board["layers"]
    observed, via_table = [], []
    names = ("Drill_PTH_Through.DRL", "Drill_NPTH_Through.DRL", "Drill_PTH_Through_Via.DRL")
    for name in z.namelist():
        leaf = name.replace("\\", "/").rsplit("/", 1)[-1].casefold()
        # A drill drawing is a reference graphic, not an NC drill program.
        if leaf.endswith(".gdd"):
            continue
        if (leaf.startswith(("drill_", "drill.", "pth_", "npth_")) or
                leaf.endswith((".drl", ".xln", ".exc", ".exl", ".ncd", ".nc", ".tap"))):
            _check(name in names, "only named through-hole and G85 drill tables supported")
    for i, name in enumerate(names):
        if name in z.namelist():
            rows = list(_bores(z.read(name).decode("utf-8-sig"), name, i != 1))
            (via_table if i == 2 else observed).extend(rows)
    refs = defaultdict(list)
    remaining = set()
    for i, row in enumerate(board["vias"]):
        _check((row.get("lo", 1), row.get("hi", depth)) == (1, depth), "blind/buried via unsupported")
        refs[_tick((row["x"], row["y"]))].append(dict(row, tag=f"v{i}", via=True, plated=True))
    for row in pads:
        if row.get("drill"):
            plated = bool(row["layers"])
            _check(not plated or sorted(row["layers"]) == list(range(1, depth + 1)), "pad span unsupported")
            refs[_tick((row["x"], row["y"]))].append(dict(row, tag=row["uid"], via=False, plated=plated))
    remaining.update(p["tag"] for rows in refs.values() for p in rows)
    _check(len(remaining) == sum(map(len, refs.values())), "duplicate drill label")
    def key(b):
        return (b["d"], *sorted((tuple(b["a"]), tuple(b["b"]))))

    vias = Counter()
    for i, hole in enumerate(observed):
        matches = [r for r in _nearby(refs, hole["xy"]) if r["tag"] in remaining
                   and hole["plated"] == r["plated"] and _slot_matches(r, hole)]
        _check(len(matches) == 1, f"unmatched or ambiguous drill {i} {hole}")
        row = matches[0]
        remaining.remove(row["tag"])
        if row["via"]:
            vias[key(hole)] += 1
        hole.update(index=i, expected=row["tag"], net=row.get("net") or "",
                    lo=1, hi=depth, layers=list(range(1, depth + 1)) if hole["plated"] else [])
    _check(not remaining, f"missing drill(s) {sorted(remaining)[:10]}")
    if names[-1] in z.namelist():
        _check(vias == Counter(map(key, via_table)), "via subsidiary table disagrees with PTH observations")
    return observed


def _regions(body):
    _check(body.startswith("G01X") and body.split("*", 1)[0].endswith("D02"), "missing D02 in region")
    loops = [body] if body.count("D02*") == 1 else re.split(r"(?=G01X-?\d+Y-?\d+D02\*)", body)
    for loop in loops:
        if not loop:
            continue
        clean = loop.replace("G01X", " ").replace("Y", " ").replace("D01*", " ").replace("D02*", " ")
        points = np.fromstring(clean, dtype=np.int64, sep=" ").reshape(-1, 2)
        _check(len(points) >= 4 and np.array_equal(points[0], points[-1]), "open or empty copper contour")
        poly = sh.Polygon(points / _GRID)
        if not poly.is_valid:
            area = poly.area
            poly = sh.make_valid(poly)
            if poly.geom_type == "GeometryCollection":
                poly = sh.union_all([x for x in poly.geoms if x.geom_type.endswith("Polygon")])
            _check(abs(poly.area - area) <= 1e-7, "self-crossing contour with ambiguous area")
        _check(poly.area > 0 and poly.is_valid, "invalid copper contour")
        yield poly


def _layer(text, label, layer, *, worklight=False):
    # G36/G37 vertices dominate large plane files. Validate each linear
    # operation, then parse its coordinates as a packed array.
    blocks = []
    def save(m):
        blocks.append(m[1])
        return f"@{len(blocks) - 1}"
    _check(not re.search(r"(?m)^\s*@", text), "bad marker in copper")
    lines = _REGION.sub(save, text).splitlines()
    section = ""
    section_regions = 0
    pos = tool = None
    macros, tools = {}, {}
    polarity = True
    headers = set()
    counters = Counter()
    needed = {"G04 Layer: " + label + "*", "%FSLAX45Y45*%", "%MOMM*%"}
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        _check("M02*" not in headers, "data after Gerber end")
        if line in needed or line == "M02*":
            _check(line not in headers, "repeated Gerber header " + line)
            headers.add(line)
            continue
        if line.startswith("G04 ") and line.endswith("*"):
            # The supported exporter puts each comment on a separate line.
            # Discarding a second command here could hide a physical short.
            _check(line.count("*") == 1, "command after Gerber comment")
            _check(not line.startswith("G04 Layer: "), "layer mismatch " + line)
            if line.endswith(" Start*"):
                # PolygonModel is a header for self-delimiting G36/G37 regions.
                # A layer can omit the PolygonModel End comment immediately
                # before Via or before Pad on a through-hole ground plane.
                _check(not section or (section == "PolygonModel" and
                       (line == "G04 Via Start*" or worklight and label == "BOTTOM"
                        and line == "G04 Pad Start*" and section_regions > 0)),
                       "nested Gerber section")
                section = line[4:-7]
                section_regions = 0
            elif line.endswith(" End*"):
                _check(section == line[4:-5], "unbalanced section " + line)
                section = ""
            continue
        if line == "G75*" or line == "G01*":
            continue
        if line in ("%LPD*%", "%LPC*%"):
            polarity = line == "%LPD*%"
            continue
        if line.startswith("%AM"):
            m = re.fullmatch(r"%AM(\w+)\*([^%]+)\*%", line)
            _check(m and m[1] not in macros, "bad aperture macro")
            macros[m[1]] = m[2]
            continue
        if line.startswith("%ADD"):
            m = re.fullmatch(r"%ADD(\d+)([A-Za-z_]\w*)(?:,([^*]+))?\*%", line)
            _check(m and m[1] not in tools, "bad aperture " + line)
            args = m[3].split("X") if m[3] else []
            _check(all(re.fullmatch(_MM, a) for a in args), "bad aperture arguments")
            values = list(map(float, args))
            tools[m[1]] = (m[2], values, _aperture(m[2], values, macros))
            continue
        m = re.fullmatch(r"(?:G54)?D(\d+)\*", line)
        if m:
            tool = tools.get(m[1])
            _check(tool, "unknown D code " + line)
            continue
        _check(needed <= headers, "missing or unsupported format/units/header")
        if line.startswith("@"):
            contours = list(_regions(blocks[int(line[1:])]))
            section_regions += 1
            geom = contours[0]
            for part in contours[1:]:
                geom = geom.symmetric_difference(part)
            _check(not geom.is_empty and geom.is_valid, "empty/invalid G36 region")
            pos = None
            row = dict(kind="region", geom=geom)
            if worklight:
                block = blocks[int(line[1:])]
                _check(block.count("D02*") == 1, "WP requires one closed contour per static G36")
                row["vertices"] = [(int(x), int(y)) for x, y in
                                   re.findall(r"G01X(-?\d+)Y(-?\d+)D0[12]\*", block)]
        else:
            m = _XY.fullmatch(line)
            _check(m, f"L{layer} unsupported copper operation {line[:100]}")
            prev, pos = pos, [int(m[1]) / _GRID, int(m[2]) / _GRID]
            if m[3] == "2":
                continue
            _check(tool is not None, "draw without aperture")
            shape, values, aperture = tool
            if m[3] == "1":
                _check(prev is not None and shape == "C" and prev != pos, "unsupported stroke")
                row = dict(kind="track", a=prev, b=pos, w=values[0])
            else:
                kind = "via" if section == "Via" else "pad"
                _check(kind != "via" or shape == "C", "uncalibrated via shape")
                form = ("roundrect" if macros.get(shape) == _ROUND else
                        "polygon" if shape in macros else {"C":"circle", "O":"oval", "R":"rect"}[shape])
                row = dict(kind=kind, x=pos[0], y=pos[1], aperture=aperture,
                           shape=form, r=values[0]/2 if form == "roundrect" else None,
                           d=values[0] if shape == "C" else None)
        kind = row["kind"]
        row.update(layer=layer, dark=polarity, section=section, raw_index=counters[kind],
                   uid=f"g{layer}:{sum(counters.values())}", net="")
        counters[kind] += 1
        yield row
    _check(headers == needed | {"M02*"}, "incomplete copper file")
    _check(not section or label == "OUTLINE" and section == "PolygonModel",
           "unclosed Gerber section")


def _outline(archive, board):
    """Compare the four real GKO centre lines, preserving multiplicity."""
    names = [n for n in archive.namelist() if n.upper().endswith(".GKO")]
    _check(len(names) == 1, "missing or ambiguous .GKO outline")
    rows = list(_layer(archive.read(names[0]).decode("utf-8-sig"), "OUTLINE", 0))
    _check(len(rows) == 4 and all(r["dark"] and r["kind"] == "track" for r in rows),
           "unsupported .GKO contour")
    def edge(a, b):
        return tuple(sorted((_tick(a), _tick(b))))
    frame = board["outline"]
    _check(Counter(edge(a, b) for a, b in zip(frame, frame[1:]+frame[:1])) ==
           Counter(edge(r["a"], r["b"]) for r in rows), ".GKO outline differs from native board")


def _label_lines(rows, board, issues):
    # Preserve multiplicity. Prefer exact lattice endpoints. Only accept
    # splits when the residual edges tile one straight model interval once.
    def key(t):
        a, b = sorted((_tick(t["a"]), _tick(t["b"])))
        return t["layer"], round(t["w"], 9), a, b
    by_axis = defaultdict(list)
    used = set()
    for j, row in enumerate(rows):
        by_axis[key(row)].append(j)
    todo, split = [], []
    def link(i, ids):
        t = board["tracks"][i]
        for j in ids:
            rows[j].update(net=t["net"], uid=f"t{i}", i=i)
            used.add(j)
    for i, t in enumerate(board["tracks"]):
        _check("mid" not in t and t["w"] > 0, "model must use straight positive-width segments")
        ids = by_axis.get(key(t))
        if ids:
            link(i, [ids.pop(0)])
        else:
            todo.append(i)
    unmatched = set(range(len(rows))) - used
    families = defaultdict(list)
    for j in unmatched:
        layer, width, p, q = key(rows[j])
        families[layer, width, _axis(p, q)].append((p, q, j))
    for i in todo:
        t = board["tracks"][i]
        layer, width, _, _ = key(t)
        options = {tuple(sorted((p, q))) for p in _tick_choices(t["a"])
                   for q in _tick_choices(t["b"]) if p != q}
        matches = []
        for a, b in options:
            candidates = families.get((layer, width, _axis(a, b)), ())
            edges = sorted((p, q, j) for p, q, j in candidates if j in unmatched and a <= p < q <= b)
            if (edges and edges[0][0] == a and edges[-1][1] == b and
                    all(x[1] == y[0] for x, y in zip(edges, edges[1:]))):
                matches.append([j for _, _, j in edges])
        if len(matches) == 1:
            ids = matches[0]
            link(i, ids)
            unmatched.difference_update(ids)
            if len(ids) > 1:
                split.append(dict(i=i, layer=layer, printed=[rows[j]["raw_index"] for j in ids]))
        elif matches:
            issues.append(dict(code="ambiguous_track", message="在半格边界有多个等宽实导候选",
                               model_id=f"t{i}", layer=layer, net=t.get("net"), a=t["a"], b=t["b"]))
        else:
            issues.append(dict(code="missing_track", message="未找到等宽且完整的实导走线", layer=layer,
                               model_id=f"t{i}", net=t.get("net"), a=t["a"], b=t["b"], w=width))
    extras = [p for p in board.get("package_features", []) if p["kind"] == "copper"]
    used_extras = set()
    for j in sorted(unmatched):
        r = rows[j]
        actual = sh.LineString([r["a"], r["b"]]).buffer(r["w"] / 2, quad_segs=32)
        for k, p in enumerate(extras):
            if k in used_extras or p["layer"] != r["layer"]:
                continue
            want = sh.Polygon(p["poly"], p.get("holes", ()))
            if actual.boundary.hausdorff_distance(want.boundary) < .00001:
                r.update(uid=p.get("key", r["uid"]), net=p.get("net") or "", package=True)
                used_extras.add(k)
                break
        else:
            issues.append(dict(code="extra_track", message="实导走线未匹配到模型线或封装铜",
                               layer=r["layer"], printed=r["raw_index"], a=r["a"], b=r["b"], w=r["w"]))
    return split, len(used_extras)


def _pad_mismatch(pad, row):
    """Compare cardinal standard lands analytically and custom outlines locally."""
    shape = pad.get("shape")
    if not shape or not all(k in pad for k in ("w", "h")):
        return None  # Geometry-only adapter. Its exposure is checked by the graph.
    w, h = pad["w"], pad["h"]
    angle = pad.get("angle", 0)
    if angle % 180 == 90:
        w, h = h, w
    x0, y0, x1, y1 = row["aperture"].bounds
    actual = (x1-x0, y1-y0)
    if shape == "oval" and abs(w-h) < 1e-12:
        shape = "circle"
    if shape == "polygon" or angle % 90 != 0:
        if not pad.get("poly"):
            return dict(expected=shape, actual=row["shape"], reason="missing pad contour")
        wanted = sh.Polygon(pad["poly"])
        distance = wanted.boundary.hausdorff_distance(_shape(row).boundary)
        # Arbitrarily rotated curved models are already flattened upstream.
        limit = 1 / _GRID if shape == "polygon" else .00025
        if distance > limit:
            return dict(expected=shape, actual=row["shape"], boundary_mm=distance, limit_mm=limit)
    elif (shape != row["shape"] or not _close((w, h), actual)
          or (shape == "roundrect" and "r" in pad and abs(pad["r"] - row["r"]) > _HALF)):
        return dict(expected=shape, actual=row["shape"], expected_wh_mm=[w, h],
                    actual_wh_mm=list(actual), expected_radius_mm=pad.get("r"),
                    actual_radius_mm=row["r"], limit_mm=_HALF)
    return None


def _label_flashes(rows, board, pads, issues):
    by_layer = defaultdict(lambda: defaultdict(list))
    available = set()
    def add(kind, layer, uid, row, i):
        slot = (kind, layer, uid)
        _check(slot not in available, "duplicate pad or via label")
        available.add(slot)
        by_layer[kind, layer][_tick((row["x"], row["y"]))].append(dict(row, slot=slot, i=i))
    for i, v in enumerate(board["vias"]):
        for layer in range(v.get("lo", 1), v.get("hi", board["layers"]) + 1):
            add("via", layer, f"v{i}", v, i)
    for p in pads:
        for layer in p["layers"]:
            add("pad", layer, p["uid"], p, None)
    for r in rows:
        kind, layer = r["kind"], r["layer"]
        candidates = [p for p in _nearby(by_layer[kind, layer], (r["x"], r["y"])) if p["slot"] in available]
        if candidates:
            # Coincident lands can be repeated. Preserve their multiplicity.
            if kind == "pad" and len(candidates) > 1:
                candidates.sort(key=lambda p: _pad_mismatch(p, r) is not None)
            p = candidates[0]
            available.remove(p["slot"])
            r.update(uid=p["slot"][2], i=p["i"], net=p.get("net") or "")
            if kind == "via" and abs(p["d"] - r["d"]) > _HALF:
                issues.append(dict(code="via_size", message="过孔焊盘直径与模型不符", layer=layer,
                                   model_id=r["uid"], actual=r["d"], expected=p["d"]))
            if kind == "pad":
                mismatch = _pad_mismatch(p, r)
                if mismatch:
                    issues.append(dict(code="pad_aperture", message="实导焊盘光圈与模型不符", layer=layer,
                                       model_id=r["uid"], **mismatch))
        else:
            issues.append(dict(code="extra_flash", message="实导闪光未匹配到设计", kind=kind,
                               layer=layer, xy=[r["x"], r["y"]]))
    for kind, layer, uid in sorted(available):
        issues.append(dict(code="missing_flash", message="设计焊盘或过孔缺少实导闪光", kind=kind,
                           layer=layer, model_id=uid))


def _worklight_contours(rows, board, issues):
    """One native static FILL per G36. Verify cyclic vertex order, including multiplicity."""
    def cycle(points):
        _check(len(points) >= 4 and points[0] == points[-1], "open WP fill")
        body = points[:-1]
        _check(len(set(body)) == len(body), "duplicate WP fill vertex")
        i = body.index(min(body))
        seq = body[i:] + body[:i]
        return tuple(min(seq, seq[:1] + seq[1:][::-1]))

    expected = {}
    for fill in board["fills"]:
        _check(fill["net"] == "GND" and fill["layer"] == 2 and not fill["holes"],
               "unsupported WP ground primitive")
        ring = [_tick(p) for p in fill["poly"]]
        key = cycle(ring + ring[:1])
        _check(key not in expected, "duplicate WP fill contour")
        expected[key] = fill
    matches = []
    for row in rows:
        key = cycle(row["vertices"])
        model = expected.pop(key, None) if row["layer"] == 2 and row["dark"] else None
        if model is None:
            issues.append(dict(code="WP_FILL_CONTOUR", message="顶点、闭合顺序、层或重数与原生底铜不符",
                               layer=row["layer"], region=row["raw_index"], vertices=row["vertices"]))
            continue
        matches.append(dict(native_id=model["native_id"], layer=2, region=row["raw_index"],
                            vertices_closed=len(key)+1, plot_xy_ticks=row["vertices"]))
    if expected or len(matches) != 6:
        issues.append(dict(code="WP_FILL_INVENTORY", message="六片原生底铜未逐轮廓匹配",
                           matched=len(matches), missing=[v["native_id"] for v in expected.values()]))
    return dict(matched=len(matches), tick_mm=1/_GRID, contours=matches)


def _label_regions(rows, board, issues):
    """Screen declared positive fill tiles before drilling, not the zone envelope.

    The exporter can slice a polygon into many G36 regions. A witness point
    groups each plot polygon with its candidate model fill. Compare summed
    area, outer bounds and the symmetric difference of the actual union.
    """
    stats = dict(named_fills=0, located_fills=0, groups_with_delta=0, assigned_regions=0,
                 package_regions=0, max_extent_error_mm=0., max_area_error_mm2=0., max_xor_mm2=0.,
                 max_area_error_per_perimeter_mm=0., screen_mm=1 / _GRID, layers={})
    fills, groups, extras = defaultdict(list), defaultdict(list), defaultdict(list)
    for i, f in enumerate(board.get("fills", [])):
        if f.get("net"):
            fills[f["layer"]].append((i, f))
    for r in rows:
        if not r["geom"].is_empty:
            groups[r["layer"]].append(r)
    for f in board.get("package_features", ()):
        if f.get("kind") == "copper":
            extras[f["layer"]].append(sh.Polygon(f["poly"], f.get("holes", ())))
    tol = 1 / _GRID + 1e-11
    # Always check plotted layers, even those with no planned fill at all.
    for layer in sorted(set(fills) | set(groups)):
        entries = fills[layer]
        planned = [sh.Polygon(np.asarray(f["poly"], dtype=float),
                              [np.asarray(ring, dtype=float) for ring in f.get("holes", ())])
                   for _, f in entries]
        index = sh.STRtree(planned)
        group = groups[layer]
        actual = [r["geom"] for r in group]
        anchors = sh.point_on_surface(actual)
        # A footprint polygon may overlap a poured plane. An independent
        # exposure of the same component must not inflate the fill area.
        aux = extras[layer]
        package = set()
        if aux:
            for i, j in zip(*sh.STRtree(aux).query(anchors, predicate="within")):
                op, feature = actual[i], aux[j]
                if (max(abs(a-b) for a, b in zip(op.bounds, feature.bounds)) <= tol
                        and abs(op.area-feature.area) <= tol*feature.length
                        and op.symmetric_difference(feature).area <= tol*feature.length):
                    package.add(i)
        assigned = defaultdict(list)
        candidates = defaultdict(list)
        for i, j in zip(*index.query(anchors, predicate="within")):
            if i not in package:
                candidates[i].append(j)
        for i, row in enumerate(group):
            if i not in candidates and i not in package:
                issues.append(dict(code="extra_region", message="实导铜区未匹配到设计填充或封装铜",
                                   layer=layer, region=row["raw_index"],
                                   bounds_mm=list(actual[i].bounds), area_mm2=actual[i].area))
        for i, js in candidates.items():
            if len(js) > 1 and board.get("geometry_check", {}).get("worklight"):
                # Adjacent same-net tiles may overlap. Do not choose an owner
                # by area alone or by a point in the overlapping strip.
                exact = [j for j in js if
                         max(abs(u-v) for u, v in zip(actual[i].bounds, planned[j].bounds)) <= tol
                         and actual[i].symmetric_difference(planned[j]).area <= tol * planned[j].length
                         and actual[i].boundary.hausdorff_distance(planned[j].boundary) <= tol]
                if len(exact) == 1:
                    js = exact
            if len(js) == 1:
                j = js[0]
                group[i]["net"] = entries[j][1]["net"]
                assigned[j].append(actual[i])
            else:
                issues.append(dict(code="ambiguous_region", message="实导铜区代表点落在多个设计填充内",
                                   layer=layer, region=group[i]["raw_index"], fills=[entries[j][0] for j in js]))
        stats["named_fills"] += len(entries)
        stats["located_fills"] += len(assigned)
        count = sum(map(len, assigned.values()))
        stats["assigned_regions"] += count
        stats["package_regions"] += len(package)
        stats["layers"][str(layer)] = dict(named_fills=len(entries), located_fills=len(assigned),
                                          assigned_regions=count, package_regions=len(package),
                                          unbound_regions=len(actual)-count-len(package))
        for j, (i, f) in enumerate(entries):
            pieces, g = assigned.get(j, ()), planned[j]
            if not pieces:
                issues.append(dict(code="missing_region", message="设计填充未匹配到任何正片实导铜区",
                                   fill=i, net=f["net"], layer=layer, expected_area_mm2=g.area))
                continue
            expected = g.area
            perimeter = g.length
            _check(perimeter > 0 and expected > 0, f"empty planned fill {i}")
            area = math.fsum(piece.area for piece in pieces)
            delta = abs(expected - area)
            # Repeated strips must not compensate for omitted metal elsewhere.
            observed = sh.union_all(pieces) if len(pieces) > 1 else pieces[0]
            xor_area = g.symmetric_difference(observed).area
            extent = max(abs(lo-hi) for lo, hi in zip(g.bounds, sh.total_bounds(pieces).tolist()))
            stats["max_extent_error_mm"] = max(stats["max_extent_error_mm"], extent)
            stats["max_area_error_mm2"] = max(stats["max_area_error_mm2"], delta)
            stats["max_xor_mm2"] = max(stats["max_xor_mm2"], xor_area)
            stats["max_area_error_per_perimeter_mm"] = max(stats["max_area_error_per_perimeter_mm"],
                                                          delta / perimeter)
            if max(delta, xor_area) > perimeter * tol or extent > tol:
                stats["groups_with_delta"] += 1
                issues.append(dict(code="region_delta", message="实导铜区的面积、并集对称差或外框超出格点筛查范围",
                                   fill=i, layer=layer, net=f["net"], count=len(pieces),
                                   expected_area_mm2=expected, summed_area_mm2=area,
                                   union_area_mm2=observed.area, delta_mm2=delta, limit_mm2=perimeter*tol,
                                   extent_error_mm=extent, extent_limit_mm=tol,
                                   xor_mm2=xor_area))
    return stats


def _shape(r):
    if r["kind"] == "region":
        return r["geom"]
    if r["kind"] == "track":
        return _stroke(r["a"], r["b"], r["w"])
    return translate(r["aperture"], xoff=r["x"], yoff=r["y"])


def _clip(ops, issues):
    # In reverse order only the *later* clear operations clip a dark shape.
    # Subsequent dark overdraw is therefore retained even in a clear window.
    clear = {}
    for r in reversed(ops):
        layer = r["layer"]
        if not r["dark"]:
            art = _shape(r)
            clear[layer] = clear[layer].union(art) if layer in clear else art
            continue
        if layer in clear and (art := _shape(r)).intersects(clear[layer]):
            r["geom"] = art.difference(clear[layer])
            if r["kind"] != "region":
                issues.append(dict(code="clipped_aperture", message="负片裁切闪光或走线，解析轴线仅供参考",
                                   layer=layer, id=r["uid"]))


def _items(ops):
    items = []
    for r in ops:
        if not r["dark"]:
            continue
        art = r["geom"] if "geom" in r else _shape(r)
        if not art.is_empty and art.area > 0:
            items.append(dict(kind=r["kind"], layer=r["layer"], id=r["uid"], net=r["net"],
                              shape=r.get("shape"),
                              geom=art, section=r["section"], index=r["raw_index"]))
    return items


def parse(archive, board):
    """Read a complete plot stack and drill tables from the same ZIP snapshot."""
    issues = []
    depth = board["layers"]
    _check(isinstance(depth, int) and 2 <= depth <= 128, "invalid layer count")
    nets = set(board["nets"])
    _check(all(isinstance(n, str) and n.strip() for n in nets), "invalid net name")
    for group in ("tracks", "vias"):
        for item in board[group]:
            _check(item.get("net") in nets, f"undeclared or missing net in {group}")
    pads = [p for c in board["components"] for p in c["pads"]]
    layers = {"GTL": (1, "TOP"), "GBL": (depth, "BOTTOM")}
    layers.update({f"G{j}": (j + 1, f"InnerLayer{j}") for j in range(1, depth - 1)})
    ops = []
    with ZipFile(archive) as z:
        copper = {}
        _check(len(z.namelist()) == len(set(z.namelist())), "duplicate ZIP member")
        for name in z.namelist():
            ext = name.rsplit(".", 1)[-1].upper()
            if re.fullmatch(r"G(?:TL|BL|\d+)", ext):
                _check(ext in layers and ext not in copper, "unrecognized/duplicate copper " + name)
                copper[ext] = name
        _check(copper.keys() == layers.keys(), "incomplete physical layer set")
        if board.get("geometry_check", {}).get("geometry") == "land-v1":
            _outline(z, board)
        drills = _drills(z, board, pads + board.get("locators", []))
        via_table = "Drill_PTH_Through_Via.DRL" in z.namelist()
        for ext, (layer, label) in sorted(layers.items(), key=lambda x: x[1][0]):
            if layer in (2, 3) and board.get("geometry_check", {}).get("trigger"):
                from ..trigger import plane_operations
                ops.extend(plane_operations(z.read(copper[ext]).decode("utf-8-sig"), label, layer, board))
                continue
            ops.extend(_layer(z.read(copper[ext]).decode("utf-8-sig"), label, layer,
                              worklight=board.get("geometry_check", {}).get("worklight", False)))
    tracks = [r for r in ops if r["dark"] and r["kind"] == "track"]
    flashes = [r for r in ops if r["dark"] and r["kind"] in ("pad", "via")]
    regions = [r for r in ops if r["dark"] and r["kind"] == "region"]
    split, ancillary = _label_lines(tracks, board, issues)
    _label_flashes(flashes, board, pads, issues)
    _clip(ops, issues)
    registration = _label_regions(regions, board, issues)
    if board.get("geometry_check", {}).get("worklight"):
        _check(all(r["dark"] for r in ops), "unexpected negative WP copper operation")
        registration["native_contours"] = _worklight_contours(regions, board, issues)
    items = _items(ops)
    def details(r, keys):
        return dict(layer=r["layer"], id=r["raw_index"], net=r["net"], section=r["section"],
                    model_id=r["uid"] if r.get("i") is not None else None, i=r.get("i"),
                    **{k: r[k] for k in keys})
    return dict(drills=drills, items=items, issues=issues,
                tracks=[details(t, ("a", "b", "w")) for t in tracks],
                flashes=[details(v, ("x", "y", "d")) for v in flashes if v["kind"] == "via"],
                stats=dict(raw_tracks=len(tracks), raw_flashes=len(flashes), raw_regions=len(regions),
                           clear_ops=sum(not op["dark"] for op in ops), package_strokes=ancillary,
                           split_tracks=split, max_chord_sag_mm=_SAG, plot_grid_mm=1 / _GRID,
                           via_table_checked=via_table, region_screen=registration))
