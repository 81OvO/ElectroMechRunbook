"""Nearest edge of a locator mask from the plot, before any tessellation.

Coordinates use Gerber 4.5 ticks. Compare squared distances without a
manufacturing tolerance. Square roots and projections also give witnesses.
"""
from decimal import Decimal, localcontext

import shapely as sh

_SCALE = 100000
_LIMIT = 4000  # 0.040 mm


def _sub(a, b):
    return a[0]-b[0], a[1]-b[1]


def _dot(a, b):
    return a[0]*b[0] + a[1]*b[1]


def _cross(a, b):
    return a[0]*b[1] - a[1]*b[0]


def _on_sweep(a, b, p, ccw):
    # For clockwise sweeps swap the endpoints. A major arc includes
    # either half-plane, a minor arc needs both, equal ends mean 360°.
    if not ccw:
        a, b = b, a
    first, second = _cross(a, p) >= 0, _cross(p, b) >= 0
    if a == b:
        return True
    return (first or second) if _cross(a, b) < 0 else (first and second)


def _segment(a, b, p, limit):
    ab, ap = _sub(b, a), _sub(p, a)
    length2 = _dot(ab, ab)
    dot = _dot(ab, ap)
    if dot <= 0 or dot >= length2:
        foot = a if dot <= 0 else b
        v = _sub(p, foot)
        d2 = _dot(v, v)
        return d2.sqrt(), foot, d2 < limit**2
    area = abs(_cross(ab, ap))
    foot = tuple(x + d * dot / length2 for x, d in zip(a, ab))
    return area / Decimal(length2).sqrt(), foot, area**2 < limit**2 * length2


def _circle(c, radius2, p, limit):
    v = _sub(p, c)
    offset2 = _dot(v, v)
    r, offset = Decimal(radius2).sqrt(), offset2.sqrt()
    foot = (tuple(x + d*r/offset for x, d in zip(c, v)) if offset else (c[0]+r, c[1]))
    # Compare |sqrt(radius2) - sqrt(offset2)| < limit exactly, even on a tie.
    rem = radius2 + offset2 - limit**2
    below = rem < 0 or rem**2 < 4 * radius2 * offset2
    return r-offset, foot, below


def _edge(a, b, c, ccw, p, limit):
    if c is None:
        return _segment(a, b, p, limit)
    u, v, w = _sub(a, c), _sub(b, c), _sub(p, c)
    r2 = _dot(u, u)
    if r2 != _dot(v, v) or not r2:
        raise ValueError("定位孔阻焊弧的首尾半径不一致，不能按解析圆判定")
    if not any(w):
        return Decimal(r2).sqrt(), a, r2 < limit**2
    if _on_sweep(u, v, w, ccw):
        gap, foot, below = _circle(c, r2, p, limit)
        return abs(gap), foot, below
    return min((_segment(q, q, p, limit) for q in (a, b)), key=lambda d: d[0])


def measure(row, drill):
    """Round unplated drill vs one C flash or a G36 line/arc region."""
    if drill["plated"] or drill.get("a") != drill.get("b"):
        raise ValueError("定位孔必须是非镀圆孔")
    x, y, diameter, slot = drill.get("npth_source", (*drill["xy"], drill["d"], False))
    if slot:
        raise ValueError("定位孔不接受 G85 槽")
    with localcontext() as ctx:
        # At most 18 fractional digits, magnitudes below 10^4 mm.
        ctx.prec = 110
        def ticks(value):
            n = Decimal(str(value))
            if not n.is_finite() or abs(n) >= 10000 or n.as_tuple().exponent < -18:
                raise ValueError("定位孔计量数据超出支持的精度或范围")
            return n * _SCALE

        p = ticks(x), ticks(y)
        hole = ticks(diameter)/2
        limit = hole + _LIMIT
        if hole <= 0:
            raise ValueError("定位孔刀径须为正数")
        if row["op"] == "flash" and row["shape"] == "C":
            source, line = "C_D03", row["line"]
            clearance, foot, below = _circle(row["flash_ticks"], (ticks(row["diameter_text"])/2)**2,
                                              p, limit)
            lines = arcs = 0
        elif row["op"] == "region" and row.get("boundaries"):
            edges = [edge for path in row["boundaries"] for edge in path]
            arcs = sum(e[2] is not None for e in edges)
            lines = len(edges)-arcs
            source = "G36_G01" if not arcs else "G36_MIXED" if lines else "G36_ARCS"
            best = None
            below = False
            for a, b, c, ccw, number in edges:
                gap, nearest, short = _edge(a, b, c, ccw, p, limit)
                below |= short
                if best is None or gap < best:
                    best, foot, line = gap, nearest, number
            # Only the sign uses the mesh. A point whose inside/outside can
            # change within the plotter sag is already much closer than 0.04.
            inside = row["poly"].covers(sh.Point(drill["xy"]))
            clearance = best if inside else -best
        else:
            raise ValueError("定位孔阻焊缺少支持的原始圆闪绘或区域边界")

        actual = (clearance-hole)/_SCALE
        return dict(source=source, straight_edges=lines, arc_edges=arcs, nearest_line=line,
                    nearest_mm=[float(v/_SCALE) for v in foot], actual_mm=float(actual),
                    rule_mm=_LIMIT/_SCALE, margin_mm=float((clearance-limit)/_SCALE),
                    below_limit=below or clearance < 0)
