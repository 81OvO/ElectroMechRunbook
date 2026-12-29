"""Footprint-local sections. No global exemption for a net pair."""
from collections import defaultdict
import math

import shapely as sh
from shapely.ops import split


def position(p):
    return (p["x"], p["y"])


def intent(board, profile):
    pads = defaultdict(list)
    for part in board["components"]:
        for pad in part["pads"]:
            pads[part["ref"], str(pad["pin"])].append(pad)
    used = set()
    rows = []
    for item in profile.get("ties", []):
        ref, layer = item["ref"], item["layer"]
        x, y = map(str, item["pins"])
        label = f"{ref}.{x}/{y}"
        sides = [pads[ref, pin] for pin in (x, y)]
        if any(len(side) != 1 for side in sides):
            raise ValueError(f"metal.tie missing or ambiguous pin at {label}")
        a, b = (side[0] for side in sides)
        nets, uids = [a["net"], b["net"]], [a["uid"], b["uid"]]
        if (not all(nets) or len(set(nets)) != 2 or nets != item["nets"]
                or used.intersection(uids) or a["layers"] != [layer] or b["layers"] != [layer]):
            raise ValueError(f"metal.tie inconsistent intent at {label}")
        used.update(uids)
        p, q = position(a), position(b)
        length = math.dist(p, q)
        width = item["band_mm"]
        if not length or not (0 < width <= min(a["w"], a["h"], b["w"], b["h"])):
            raise ValueError(f"metal.tie invalid land or band {label}")
        dx, dy = ((q[i]-p[i])/length for i in (0, 1))

        def local(u, v):
            return [q[0]+dx*u-dy*v, q[1]+dy*u+dx*v]

        # A straight bridge is cut at its midpoint. An inset rectangular sense
        # land is cut along three edges, leaving the outgoing trace untouched.
        if item["kind"] == "bridge":
            half = item["cut_width_mm"]/2
            if not (width/2 < half <= max(a["w"], a["h"], b["w"], b["h"])):
                raise ValueError(f"metal.tie section outside local lands {label}")
            path = [local(-length/2, v) for v in (-half, half)]
        elif item["kind"] == "inset":
            if b["shape"] != "rect" or not (0 < item["leadout_mm"] < width/2):
                raise ValueError(f"metal.tie unsupported inset {label}")
            offsets = [(u-q[0],v-q[1]) for u,v in b["poly"]]
            front = max(abs(u*dx+v*dy) for u,v in offsets)
            side = max(abs(v*dx-u*dy) for u,v in offsets)
            # Round the measured extents, not the plotted copper.
            front, side = round(front, 10), round(side, 10)
            if abs(4*front*side - sh.Polygon(b["poly"]).area) > 1e-9:
                raise ValueError(f"metal.tie land is skew to section {label}")
            tip = front + item["leadout_mm"]
            path = [local(t,v) for t,v in ((tip,-side),(-front,-side),(-front,side),(tip,side))]
        else:
            raise ValueError(f"metal.tie unsupported kind {label}")
        rows.append(dict(site=label, pins=uids, nets=nets, layer=layer, centers=[list(p), list(q)],
                         cut=path, band_mm=width, kind=item["kind"], local_connected=False,
                         split=False, isolated_after_cut=False))
    return rows


def partition(images, ties, failures):
    """Apply each zero-area cut once. Require two separately anchored pieces."""
    for tie in ties:
        layer = tie["layer"]
        pieces = images[layer]
        path = sh.LineString(tie["centers"])
        band = path.buffer(tie["band_mm"]/2, cap_style="flat")
        a, b = map(sh.Point, tie["centers"])
        hit = [int(i) for i in sh.STRtree(pieces).query(a, predicate="covered_by")]
        if len(hit) == 1 and pieces[hit[0]].covers(band):
            tie["local_connected"] = True
            g = pieces[hit[0]]
            parts = list(split(g, sh.LineString(tie["cut"])).geoms)
            if len(parts) == 2:
                if parts[1].covers(a):
                    parts.reverse()
                if (parts[0].covers(a) and parts[1].covers(b)
                        and abs(sum(p.area for p in parts)-g.area) <= 1e-8):
                    shared = parts[0].intersection(parts[1]).length
                    tie["common_boundary_mm"] = shared
                    if shared > 0:
                        tie["split"] = True
                        pieces[hit[0]] = parts[0]
                        pieces.append(parts[1])
                        continue
        failures.append(dict(code="tie_unseparated" if tie["local_connected"] else "tie_missing",
                             message=f"{tie['site']} 局部铜带切开后未分离" if tie["local_connected"]
                             else f"{tie['site']} 局部未形成连续铜带",
                             site=tie["site"], layer=layer, band_mm=tie["band_mm"],
                             nets=tie["nets"], cut=tie["cut"]))


def bypass(ties, terminals, graph, failures):
    """Remove a single tie while restoring all other physical joins."""
    endpoints = []
    for row in ties:
        left, right = (terminals[p]["nodes"] for p in row["pins"])
        endpoints.append((left, right))
    for k, row in enumerate(ties):
        left, right = endpoints[k]
        other = graph.copy()
        for j, (p, q) in enumerate(endpoints):
            if j != k and ties[j]["split"]:
                other.join(p + q)
        roots = [sorted({other.root(node) for node in side}) for side in (left, right)]
        row["cut_roots"] = roots
        row["bypass"] = bool(set(roots[0]) & set(roots[1]))
        row["isolated_after_cut"] = (row["split"] and all(len(rs) == 1 for rs in roots)
                                     and not row["bypass"])
        if row["bypass"]:
            failures.append(dict(code="tie_bypass", message=f"{row['site']} 单独切开后仍连通",
                                 site=row["site"], nets=row["nets"], cut_roots=roots))
        elif row["split"] and not row["isolated_after_cut"]:
            failures.append(dict(code="tie_ambiguous", message=f"{row['site']} 端点不完整，旁路未证",
                                 site=row["site"], cut_roots=roots))
