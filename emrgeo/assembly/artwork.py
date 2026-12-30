"""Read CLI Gerber openings and measure same-face ink contacts, in mm.

The supported language is intentionally bounded. No CAD aperture is used
to crop a plot, and repeated strokes do not add their common area twice.
"""
from __future__ import annotations

from collections import Counter
from math import acos, atan2, ceil, cos, dist, pi, sin, tau
import re
from zipfile import ZipFile

import shapely as sh
from shapely.affinity import translate

from .util import positive_area


SAG_MM = 0.00005             # Chord tolerance for circles and stroke axes
GRID_MM = 0.00001
_PLOTS = {"S": ("mask", "SOLDER_MASK"), "P": ("paste", "PASTE_MASK"), "O": ("silk", "SILK")}
_SIDES = {"T": ("top", "TOP"), "B": ("bottom", "BOT")}
_FORMAT = "%FSLAX45Y45*%"
_UNITS = "%MOMM*%"
_COORD = re.compile(r"(?:G0([123]))?X(-?\d{1,9})Y(-?\d{1,9})(?:I(-?\d{1,9})J(-?\d{1,9}))?D0([123])\*")
_TOOL = re.compile(r"(?:G54)?D([1-9]\d+)\*")
_APERTURE = re.compile(r"%ADD([1-9]\d+)(C|O|R|RoundRect),(-?\d+(?:\.\d+)?(?:X-?\d+(?:\.\d+)?)*)\*%")
# Recognize the body, not just the user-defined macro name. The four centers
# bound a quadrilateral. Macro primitives are four disks, four flat-ended
# vector lines of diameter $1 and a closed, filled interior.
_ROUND_RECT = (
    "%AMRoundRect*1,1,$1,$2,$3*1,1,$1,$4,$5*1,1,$1,0-$2,0-$3*1,1,$1,0-$4,0-$5*"
    "20,1,$1,$2,$3,$4,$5,0*20,1,$1,$4,$5,0-$2,0-$3,0*20,1,$1,0-$2,0-$3,0-$4,0-$5,0*"
    "20,1,$1,0-$4,0-$5,$2,$3,0*4,1,4,$2,$3,$4,$5,0-$2,0-$3,0-$4,0-$5,$2,$3,0*%"
)


def _check(value, message):
    if not value:
        raise ValueError(message)


def _stroke(axis, width):
    _check(0 < width < 2000, "invalid stroke diameter")
    # Use the same chord error bound for wide and thin apertures.
    q = max(8, ceil(pi / (4 * acos(max(-1, 1 - 2 * SAG_MM / width)))))
    return sh.buffer(axis, width / 2, quad_segs=q)


def _image(shape, args, has_macro):
    _check(all(abs(p) < 2000 for p in args), "out-of-range aperture parameter")
    if shape == "C" and len(args) == 1:
        return _stroke(sh.Point(0, 0), args[0])
    if shape in ("R", "O") and len(args) == 2 and min(args) > 0:
        w, h = args
        if shape == "R":
            return sh.box(-w / 2, -h / 2, w / 2, h / 2)
        x, y = max(w - h, 0) / 2, max(h - w, 0) / 2
        axis = sh.LineString([(-x, -y), (x, y)]) if x or y else sh.Point(0, 0)
        return _stroke(axis, min(w, h))
    if shape == "RoundRect" and has_macro and len(args) == 5:
        d, x, y, u, v = args
        # An axis-aligned rectangle with edge strips and circular corners is
        # exactly its round offset. Reject other variants of the macro.
        _check(x * y != 0 and ((x, y) == (-u, v) or (x, y) == (u, -v)),
               "unsupported rotated or degenerate RoundRect")
        return _stroke(sh.box(-abs(x), -abs(y), abs(x), abs(y)), d)
    raise ValueError(f"unsupported aperture or missing macro: {shape} {args}")


def _curve(start, end, offset, ccw):
    x, y = start[0] + offset[0], start[1] + offset[1]
    r = dist(start, (x, y))
    mismatch = abs(r - dist(end, (x, y)))
    _check(0 < r < 10000 and mismatch <= 3 * GRID_MM + 1e-10, "invalid arc radii")
    a, b = (atan2(p[1] - y, p[0] - x) for p in (start, end))
    sign = 1 if ccw else -1
    sweep = sign * ((sign * (b - a)) % tau or tau)
    n = max(2, ceil(abs(sweep) / (2 * acos(max(-1, 1 - SAG_MM / r)))))
    pts = [(x + r * cos(a + sweep * (i / n)), y + r * sin(a + sweep * (i / n)))
           for i in range(1, n)]
    return [start, *pts, end], mismatch


def _region(paths):
    result = None
    for path in paths:
        _check(len(path) >= 4 and path[0] == path[-1], "open or empty region contour")
        polygon = sh.Polygon(path)
        _check(polygon.is_valid and polygon.area > 0, "invalid region contour")
        if result is None:
            result = polygon
        else:
            _check(result.boundary.disjoint(polygon.boundary), "crossing region contours")
            result = result.symmetric_difference(polygon)
    _check(result is not None and result.is_valid and result.area > 0, "invalid region")
    return result


def _parse(raw, header):
    """One Gerber statement per line. Preserve unmerged dark ordinals."""
    seen, tools, output = set(), {}, []
    # Keep source primitives apart from the mesh used in area/intersection tests.
    circles = {}
    tick = None
    section, mode, point, tool, paths = "", "1", None, None, None
    multi, macro, done = False, False, False
    max_radial = 0.0
    for line, raw_token in enumerate(raw.splitlines(), 1):
        token = raw_token.strip()
        if not token:
            continue
        _check(not done, f"trailing data after M02 at line {line}")
        if token.startswith("G04 ") and token.endswith("*") and "*" not in token[:-1]:
            label = token[4:-1]
            if label.startswith("Layer: "):
                _check(label == "Layer: " + header and "layer" not in seen, "wrong/duplicate layer")
                seen.add("layer")
            elif label.endswith(" Start"):
                section = label[:-6]
            elif label.endswith(" End"):
                section = ""
            continue
        if token in (_FORMAT, _UNITS):
            _check(token not in seen, "duplicate units/format")
            seen.add(token)
            continue
        _check(_FORMAT in seen and _UNITS in seen, "expected absolute 4.5 mm Gerber")
        if token == "M02*":
            done = True
            continue
        if token == "G75*":
            multi = True
            continue
        if token in ("G01*", "G02*", "G03*"):
            mode = token[2]
            continue
        if token == "%LPD*%" and paths is None:
            continue
        if token == _ROUND_RECT and not macro and paths is None:
            macro = True
            continue
        if token.startswith("%ADD"):
            m = _APERTURE.fullmatch(token)
            _check(m and paths is None and m[1] not in tools, f"unsupported/duplicate aperture L{line}")
            args = list(map(float, m[3].split("X")))
            tools[m[1]] = (m[2], args, _image(m[2], args, macro))
            if m[2] == "C":
                circles[m[1]] = m[3]
            continue
        if token.startswith(("G54", "D")):
            m = _TOOL.fullmatch(token)
            _check(m and paths is None and m[1] in tools, f"invalid tool selection L{line}")
            tool = m[1]
            continue
        if token == "G36*":
            _check(paths is None, "nested G36")
            paths, boundaries, first_line = [], [], line
            continue
        if token == "G37*":
            _check(paths is not None, "unexpected G37")
            output.append(dict(op="region", poly=_region(paths), section=section, line=first_line,
                               end_line=line, tool=None, boundaries=boundaries))
            paths = None
            continue
        m = _COORD.fullmatch(token)
        _check(m, f"unsupported statement L{line}: {token[:90]}")
        interpolation, x, y, i, j, command = m.groups()
        mode = interpolation or mode
        prev, tick = tick, (int(x), int(y))
        start, point = point, (tick[0] / 100000, tick[1] / 100000)
        _check(i is None or command == "1" and mode != "1", f"unexpected center offset L{line}")
        if command == "2":
            if paths is not None:
                paths.append([point])
                boundaries.append([])
            continue
        if command == "3":
            _check(tool and paths is None, f"flash without tool or inside region L{line}")
            shape, _, im = tools[tool]
            output.append(dict(op="flash", poly=translate(im, *point), section=section, line=line,
                               tool=tool, shape=shape))
            if shape == "C":
                output[-1].update(flash_ticks=tick, diameter_text=circles[tool])
            continue
        _check(start is not None, f"draw without position L{line}")
        if mode == "1":
            if paths is not None:
                _check(paths, "region missing D02")
                paths[-1].append(point)
                boundaries[-1].append((prev, tick, None, None, line))
                continue
            axis = [start, point]
        else:
            _check(multi and i is not None, f"arc requires G75 and I/J L{line}")
            axis, mismatch = _curve(start, point, (int(i) / 100000, int(j) / 100000), mode == "3")
            max_radial = max(max_radial, mismatch)
            if paths is not None:
                _check(paths, "region missing D02")
                paths[-1].extend(axis[1:])
                center = (prev[0] + int(i), prev[1] + int(j))
                boundaries[-1].append((prev, tick, center, mode == "3", line))
                continue
        _check(tool and tools[tool][0] == "C", f"draw requires circular aperture L{line}")
        width = tools[tool][1][0]
        linework = sh.Point(point) if start == point and mode == "1" else sh.LineString(axis)
        output.append(dict(op="line" if mode == "1" else "arc", poly=_stroke(linework, width),
                           section=section, line=line, tool=tool, width_mm=width))
    _check(done and "layer" in seen and paths is None, "missing header/end or unterminated region")
    return output, dict(counts=dict(Counter(item["op"] for item in output)),
                        max_arc_radial_residual_mm=max_radial, tools=len(tools))


def read(data, layers, needs_paste):
    """Decode the very bytes bound to the post-drill copper by the caller."""
    windows, ink = [], {"plots": {}}
    with ZipFile(data) as archive:
        for side, (_, face) in _SIDES.items():
            layer = 1 if side == "T" else layers
            for letter, (kind, role) in _PLOTS.items():
                ext = ".G" + side + letter
                names = [n for n in archive.namelist() if n.upper().endswith(ext)]
                key = kind + ":" + side
                if not names and kind == "paste" and layer not in needs_paste:
                    ink["plots"][key] = dict(file=None, absent="no paste demand on this face")
                    continue
                _check(len(names) == 1, f"missing or duplicate {ext} plot")
                name = names[0]
                _check(archive.getinfo(name).file_size <= 32 * 1024 ** 2, f"oversize plot {name}")
                try:
                    rows, meta = _parse(archive.read(name).decode("utf-8-sig"), face + "_" + role)
                except ValueError as e:
                    raise ValueError(f"{name}: {e}") from e
                ink["plots"][key] = dict(file=name, **meta)
                if kind == "silk":
                    ink[side] = rows
                else:
                    windows.extend(dict(row, id=f"{key}:{i}", kind=kind, side=side, layer=layer)
                                   for i, row in enumerate(rows))
    return windows, ink


def _contacts(windows, strokes, tree):
    """Pairwise intersections, then union within each window and across all windows."""
    if not windows or not strokes:
        return [], 0.0
    faces = [w["poly"] for w in windows]
    iw, ii = tree.query(faces, predicate="intersects")
    if not iw.size:
        return [], 0.0
    pieces = sh.intersection([faces[i] for i in iw], tree.geometries[ii])
    by_window = {}
    for a, b, part, area in zip(iw, ii, pieces, sh.area(pieces)):
        if area > 0:
            by_window.setdefault(int(a), []).append((int(b), part, float(area)))
    details, totals = [], []
    for idx, pairs in sorted(by_window.items()):
        aperture = windows[idx]
        joint = sh.union_all([g for _, g, _ in pairs])
        totals.append(joint)
        if not positive_area(joint):
            continue
        ops = [dict(ordinal=j, area_mm2=area, **{k: v for k, v in strokes[j].items() if k != "poly"})
               for j, _, area in sorted(pairs)]
        details.append(dict(window=aperture["id"], side=aperture["side"], layer=aperture["layer"],
                            pads=aperture.get("pads", []), nets=aperture.get("nets", []),
                            refs=aperture.get("refs", []), window_tool=aperture.get("tool"),
                            window_line=aperture.get("line"), window_op=aperture.get("op"),
                            window_mm2=aperture["poly"].area, area_mm2=joint.area,
                            bounds_mm=list(joint.bounds), operations=ops))
    return details, sh.union_all(totals).area


def screen(windows, ink, marks):
    """Check for blank declared faces and ink contacts, without claiming glyph recognition."""
    # These are native silk IDs, independent of copper layer count. Free text
    # has no visibility field in the export, while attributes carry one.
    visible = Counter()
    for item in marks:
        layer, shown = item["layer"], item.get("visible", True)
        _check(layer in (3, 4) and type(shown) is bool, "invalid silk face or visibility")
        if shown and item["text"].strip():
            visible["T" if layer == 3 else "B"] += 1
    summary, findings = {}, []
    for side, (face, _) in _SIDES.items():
        strokes = ink[side]
        tree = sh.STRtree([s["poly"] for s in strokes])
        summary[f"silk_{face}_operations"] = len(strokes)
        summary[f"silk_{face}_declared_texts"] = visible[side]
        if visible[side] and not strokes:
            findings.append(dict(code="SILK_EMPTY", side=side, declared=visible[side], operations=0,
                                 message=f"{'顶' if side == 'T' else '底'}面声明了 {visible[side]} 段可见文字，"
                                         "丝印制造图却无绘图操作",
                                 unverified="请核对导出设置及实物标识，未逐字检查内容和可读性"))
        for kind, name in (("mask", "阻焊"), ("paste", "膏")):
            group = [w for w in windows if w["kind"] == kind and w["side"] == side]
            rows, total_area = _contacts(group, strokes, tree)
            stem = f"silk_{kind}_{face}"
            summary[stem + "_mm2"] = total_area
            summary[stem + "_windows"] = len(rows)
            summary[stem + "_total"] = len(group)
            for row in rows:
                target = "、".join(row["pads"] or row["refs"]) or row["window"]
                risk = "油墨可能覆盖露铜" if kind == "mask" else "油墨可能影响锡膏印刷"
                findings.append(dict(code=f"silk_{kind}",
                                     message=f"{'顶' if side == 'T' else '底'}面丝印压{name}窗 {target}，"
                                             f"投影重合 {row['area_mm2']:.9g} mm²，{risk}。",
                                     risk=risk, unverified="制板端裁字、套准公差、实物油墨与焊接结果未证",
                                     **row))
    for kind in ("mask", "paste"):
        prefix = f"silk_{kind}_"
        summary[prefix + "windows"] = sum(summary[prefix + face + "_windows"] for face, _ in _SIDES.values())
    return dict(status="fail" if findings else "pass", summary=summary, findings=findings,
                plots=ink["plots"], chord_sag_mm=SAG_MM,
                basis="同面全部丝印与完整实导开窗求交后取并集。逐窗、逐操作面积存在重叠，不能相加。")
