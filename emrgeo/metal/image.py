"""Merge physical copper and subtract the actual tool paths on each layer."""
from collections import defaultdict
import math

import numpy as np
import shapely as sh


# GEOS 3.12+ can merge disjoint subsets separately. The ordinary union
# preserves the same polygons on stacks without that optimization.
_union = (getattr(sh, "disjoint_subset_union_all", sh.union_all)
          if sh.geos_version >= (3, 12) else sh.union_all)


def drill_images(drills, count, failures):
    tools = []
    for d in drills:
        if (not 1 <= d["lo"] <= d["hi"] <= count or not isinstance(d["plated"], bool)
                or not math.isfinite(d["d"]) or not 0 < d["d"] < 2000):
            raise ValueError("metal: invalid hole span, plating or diameter")
        radius = d["d"]/2
        seg = max(8, math.ceil(math.pi/(4*math.acos(max(-1, 1-.00005/radius)))))
        a, b = tuple(d["a"]), tuple(d["b"])
        tools.append((sh.Point(a) if a == b else sh.LineString((a, b))).buffer(radius, quad_segs=seg))
    if tools:
        for i, j in zip(*sh.STRtree(tools).query(tools, predicate="intersects")):
            if i < j:
                p, q = drills[i], drills[j]
                if min(p["hi"], q["hi"]) >= max(p["lo"], q["lo"]):
                    failures.append(dict(code="drill_overlap", message="钻孔轮廓相交且层跨重合",
                                         drills=[p["expected"], q["expected"]]))
    return tools


def polygons(geometry):
    if geometry.is_empty:
        return
    if geometry.geom_type == "Polygon":
        yield geometry
    elif hasattr(geometry, "geoms"):
        for part in geometry.geoms:
            yield from polygons(part)
    else:
        raise ValueError("metal: non-area copper after plotting")


def as_polygon(entry):
    poly = sh.Polygon(np.asarray(entry["poly"], dtype=float),
                      [np.asarray(a, dtype=float) for a in entry.get("holes", [])])
    if poly.is_empty or not poly.is_valid:
        raise ValueError("metal: invalid or empty polygon")
    return poly


def as_fill(entry):
    g = entry["geom"]
    return dict(layer=entry["layer"], net=entry["net"],
                poly=sh.get_coordinates(g.exterior)[:-1].tolist(),
                holes=[sh.get_coordinates(ring)[:-1].tolist() for ring in g.interiors])


def _touching(parts, layer, failures):
    """Join shared edges but keep zero-width point contacts separate."""
    if len(parts) < 2:
        return parts
    shapes = np.asarray(parts, dtype=object)
    # Eliminate self-comparisons before GEOS tests. Prepare large planes
    # only once and put them on the indexed side of the predicate.
    i, j = sh.STRtree(shapes).query(shapes)
    pick = i < j
    i, j = i[pick], j[pick]
    sizes = sh.get_num_coordinates(shapes)
    flip = sizes[i] < sizes[j]
    sh.prepare(shapes)
    hits = sh.intersects(shapes[np.where(flip,j,i)], shapes[np.where(flip,i,j)])
    linked = set()
    for a, b in zip(i[hits], j[hits]):
        cross = parts[a].intersection(parts[b])
        if cross.area > 0 or cross.length > 0:
            linked.update((int(a), int(b)))
        else:
            failures.append(dict(code="point_touch", message="同层铜岛仅点接触，未计入导通",
                                 layer=layer, points=sh.get_coordinates(cross).tolist()))
    if not linked:
        return parts
    merged = _union([parts[k] for k in sorted(linked)])
    return [p for k, p in enumerate(parts) if k not in linked] + list(polygons(merged))


def subtract(pieces, cutters):
    """Clip per island. Avoid a full plane overlay for every single hole."""
    if not cutters or not pieces:
        return pieces
    groups = defaultdict(list)
    i, j = sh.STRtree(pieces).query(cutters)
    for d, f in zip(i,j):
        groups[int(f)].append(cutters[d])
    result = []
    for k, g in enumerate(pieces):
        hits = groups.get(k)
        if not hits:
            result.append(g)
        else:
            holes = hits[0] if len(hits) == 1 else _union(hits)
            result.extend(polygons(g.difference(holes)))
    return result


def images_from_art(count, art, failures):
    drills = art["drills"]
    tools = drill_images(drills, count, failures)
    by_layer = {n: [] for n in range(1, count + 1)}
    for op in art["items"]:
        by_layer[op["layer"]].append(op["geom"])
    images, layers = {}, {}
    for layer, features in by_layer.items():
        span = [i for i, d in enumerate(drills) if d["lo"] <= layer <= d["hi"]]
        parts = list(polygons(_union(features))) if features else []
        # Test before subtraction. An unplated bore can remove an entire flash.
        npth = [i for i in span if not drills[i]["plated"]]
        if npth and parts:
            intersect = sh.STRtree(parts).query([tools[i] for i in npth], predicate="intersects")
            for ix in sorted(set(map(int, intersect[0]))):
                d = drills[npth[ix]]
                failures.append(dict(code="npth_intersects_copper", message="非金属孔切入实铜",
                                     layer=layer, drill=d["expected"], xy=d["xy"], d=d["d"]))
        parts = subtract(parts, [tools[i] for i in span])
        images[layer] = _touching(parts, layer, failures)
        layers[str(layer)] = dict(islands=len(images[layer]), holes=len(span),
                                  copper_mm2=math.fsum(g.area for g in images[layer]))
    if not any(images.values()):
        raise ValueError("metal: no physical copper")
    return images, tools, layers
