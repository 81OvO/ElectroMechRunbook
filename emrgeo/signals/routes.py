"""Ordered pin-to-pin paths and projections at a specified centre spacing."""
from collections import defaultdict
from math import dist, fsum, isfinite

from shapely import LineString, MultiLineString

EPS = 1e-9  # Numerical equality only, in mm for distances.


def number(value, label, *, positive=False):
    if (type(value) not in (int, float) or not isfinite(value)
            or (value <= 0 if positive else value < 0)):
        raise ValueError(f"Invalid {label}")
    return value


def point(record):
    return record["x"], record["y"]


def chain(board, pads, net, src, dst):
    """Order all segments on one two-terminal net, using only explicit via hops."""
    terminals = []
    for name in (src, dst):
        pad = pads.get(name)
        if not pad or pad["net"] != net or len(pad["layers"]) != 1 or pad.get("drill", 0):
            raise ValueError(f"{name} must be an unambiguous surface terminal on {net}")
        terminals.append((pad["layers"][0], point(pad)))
    if src == dst or terminals[0] == terminals[1] or sum(p["net"] == net for p in pads.values()) != 2:
        raise ValueError(f"Expected two distinct terminals on {net}")

    edges = defaultdict(list)
    shapes = defaultdict(list)
    count = 0

    def link(a, b, kind, index):
        nonlocal count
        edges[a].append((b, kind, index))
        edges[b].append((a, kind, index))
        count += 1

    for i, track in enumerate(board["tracks"]):
        if track["net"] != net:
            continue
        layer, a, b = track["layer"], tuple(track["a"]), tuple(track["b"])
        if (type(layer) is not int or not 1 <= layer <= board["layers"]
                or track.get("mid") is not None or len(a) != 2 or len(b) != 2
                or not all(isfinite(x) for x in a + b) or dist(a, b) <= EPS):
            raise ValueError(f"Expected a straight nonempty track at index {i}")
        number(track["w"], "track width", positive=True)
        link((layer, a), (layer, b), "track", i)
        shapes[layer].append((a, b))
    if not shapes or any(not MultiLineString(lines).is_simple for lines in shapes.values()):
        raise ValueError(f"Missing, overlapping or self-crossing signal path on {net}")

    for i, via in enumerate(board["vias"]):
        if via["net"] != net:
            continue
        ends = [v for v in edges if via["lo"] <= v[0] <= via["hi"] and v[1] == point(via)]
        if len(ends) != 2:
            raise ValueError(f"Unresolved layer change at via {i}")
        link(*ends, "via", i)

    here, stop = terminals
    if any(len(edges[t]) != 1 for t in terminals):
        raise ValueError(f"Expected centre entry at both terminals of {net}")
    used, segments, changes = set(), [], []
    while here != stop:
        choices = [e for e in edges[here] if e[1:] not in used]
        if len(choices) != 1:
            raise ValueError(f"Broken or branching signal path on {net}")
        there, kind, index = choices[0]
        used.add((kind, index))
        if kind == "via":
            changes.append(dict(via=index, from_layer=here[0], to_layer=there[0]))
        else:
            segments.append(dict(track=index, layer=here[0], a=here[1], b=there[1],
                                 width_mm=board["tracks"][index]["w"], xy_mm=dist(here[1], there[1])))
        here = there
    if len(used) != count:
        raise ValueError(f"Untraversed signal geometry on {net}")
    z = board.get("layer_z_mm")
    dz = fsum(abs(z[v["from_layer"]-1] - z[v["to_layer"]-1]) for v in changes) if z else None
    xy = fsum(s["xy_mm"] for s in segments)
    return dict(net=net, src=src, dst=dst, segments=segments, changes=changes,
                xy_mm=xy, z_mm=dz, length_3d_mm=xy + dz if z else None)


def _segments(arm):
    along = 0.0
    for s in arm["segments"]:
        start, length = complex(*s["a"]), s["xy_mm"]
        unit = (complex(*s["b"]) - start) / length
        yield along, s["layer"], start, unit, length, s["width_mm"], LineString([s["a"], s["b"]])
        along += length


def measure(positive, negative, spacing, tolerance):
    """Longest ordered set of whole parallel overlaps on a consistent side."""
    spans, gaps = [], []
    other = list(_segments(negative))
    for x, layer, a, u, size, width, line in _segments(positive):
        for y, peer_layer, b, v, length, peer_width, peer in other:
            if layer != peer_layer:
                continue
            gap = line.distance(peer) - (width + peer_width) / 2
            gaps.append(gap)
            offset = (b-a)/u
            if (gap <= 0 or abs(u-v) > EPS or abs(abs(offset.imag) - spacing) > tolerance + EPS):
                continue
            lo, hi = max(0., offset.real), min(size, offset.real+length)
            if hi-lo > EPS:
                spans.append((x+lo, y+lo-offset.real, hi-lo, offset.imag > 0))
    ends = []
    for x, y, length, side in sorted(spans):
        prior = max((score for p, n, sign, score in ends
                     if sign == side and p <= x + EPS and n <= y + EPS), default=0.)
        ends.append((x+length, y+length, side, prior+length))
    common = max((row[-1] for row in ends), default=0.)
    longer = max(positive["xy_mm"], negative["xy_mm"])
    a, b = positive["length_3d_mm"], negative["length_3d_mm"]
    return dict(parallel_mm=common, min_edge_gap_mm=min(gaps, default=None),
                uncoupled_mm=max(0., longer-common), paired_fraction=min(1., common/longer),
                skew_xy_mm=abs(positive["xy_mm"] - negative["xy_mm"]),
                skew_3d_mm=abs(a-b) if a is not None and b is not None else None)
