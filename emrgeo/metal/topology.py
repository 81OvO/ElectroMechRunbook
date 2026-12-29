"""Electrical connectivity from post-drill areas, before applying any net names."""
from collections import defaultdict

import numpy as np
import shapely as sh

from .image import as_polygon
from .joins import bypass, partition


class Graph:
    def __init__(self, size):
        self.parents = list(range(size))

    def root(self, x):
        while self.parents[x] != x:
            self.parents[x] = self.parents[self.parents[x]]
            x = self.parents[x]
        return x

    def join(self, nodes):
        roots = {self.root(i) for i in nodes}
        if roots:
            first = min(roots)
            for i in roots:
                self.parents[i] = first

    def copy(self):
        other = Graph(0)
        other.parents = self.parents[:]
        return other


class Copper:
    def __init__(self, images):
        self.pieces, self.offset, self.index = [], {}, {}
        for layer, geoms in images.items():
            self.offset[layer] = len(self.pieces)
            sh.prepare(geoms)
            self.index[layer] = sh.STRtree(geoms)
            for g in geoms:
                self.pieces.append(dict(layer=layer, id=len(self.pieces), geom=g, net=""))
        self.graph = Graph(len(self.pieces))
        self.partial = []

    def contacts(self, layer, g):
        # Require area, not a point or coincident edge.
        for j in sorted(map(int, self.index[layer].query(g))):
            key = self.offset[layer] + j
            p = self.pieces[key]["geom"]
            if p.intersects(g) and not p.touches(g):
                yield key

    def plate(self, tools, drills, failures):
        reached = [[] for _ in drills]
        contacts = [[] for _ in drills]
        # Equality of the complete interior ring, including every arc vertex
        # and both slot ends, is a stronger witness than a nearby point probe.
        fingerprints = sh.to_wkb(sh.normalize(sh.get_exterior_ring(tools)))
        for layer, tree in self.index.items():
            ids = [i for i, d in enumerate(drills) if d["plated"] and d["lo"] <= layer <= d["hi"]]
            if not ids:
                continue
            rings, owners = sh.get_rings(tree.geometries, return_index=True)
            inner = np.diff(owners, prepend=-1) == 0
            lookup = defaultdict(list)
            for key,j in zip(sh.to_wkb(sh.normalize(rings[inner])), owners[inner]):
                lookup[key].append(self.offset[layer]+int(j))
            for k in ids:
                d = drills[k]
                hits = lookup.get(fingerprints[k], [])
                if not hits:
                    # Different start vertex or a collinear node introduced
                    # by overlay may defeat byte equality. Require a real void.
                    hits = [self.offset[layer]+int(j)
                            for j in tree.query(tools[k].exterior, predicate="covered_by")
                            if tree.geometries[j].touches(tools[k])]
                if len(hits) == 1:
                    reached[k].append(layer)
                    contacts[k].extend(hits)
                else:
                    # A partial wall is unsafe to count as a proven connection.
                    # Retain its possible shorting paths separately.
                    hits = [self.offset[layer]+int(j)
                            for j in tree.query(tools[k].exterior, predicate="intersects")]
                    row = dict(code="barrel_contact", message="未证完整孔壁接铜，局部接触不计为可靠导通",
                               layer=layer, drill=d["expected"], d=d["d"], xy=d["xy"],
                               partial=hits, expected_net=d["net"])
                    self.partial.append((k, row))
                    failures.append(row)
        for k, d in enumerate(drills):
            d["layers"] = reached[k]
            self.graph.join(contacts[k])
        return contacts


def anchor(board, copper, ties, failures):
    pads = {}
    refs = {}
    nets = board["nets"]
    if len(nets) != len(set(nets)) or any(not n for n in nets):
        raise ValueError("metal: ambiguous net declarations")
    by_net = {n: [] for n in nets}
    for comp in board["components"]:
        for p in comp["pads"]:
            if p["uid"] in pads or (p["net"] and p["net"] not in by_net):
                raise ValueError(f"metal: duplicate pad or undeclared net {p['uid']}")
            if not p["layers"]:
                if p["net"]:
                    raise ValueError(f"metal: named terminal without a physical layer {p['uid']}")
                continue
            pads[p["uid"]] = p
            refs[p["uid"]] = comp["ref"]
    exclusions = {t["pins"][0]: as_polygon(pads[t["pins"][1]]).buffer(.00001)
                  for t in ties if t["kind"] == "inset" and t["split"]}
    terminals = {}
    anchors, nc = defaultdict(set), defaultdict(set)
    for uid, p in pads.items():
        land = as_polygon(p)
        if uid in exclusions:
            # Do not give the inset sense land to its parent too.
            land = land.difference(exclusions[uid])
        nodes, bad_layers = [], []
        for layer in p["layers"]:
            hit = list(copper.contacts(layer, land))
            if len({copper.graph.root(j) for j in hit}) != 1:
                bad_layers.append(layer)
            nodes.extend(hit)
        roots = sorted({copper.graph.root(j) for j in nodes})
        good = len(roots) == 1 and not bad_layers
        if not good:
            failures.append(dict(code="terminal", message="焊盘缺铜、接入多岛或跨层断开",
                                 uid=uid, ref=refs[uid], pin=p["pin"], net=p["net"],
                                 bad_layers=bad_layers, roots=roots))
        terminals[uid] = dict(ref=refs[uid], pin=p["pin"], net=p["net"], nodes=nodes,
                              roots=roots, complete=good)
        if p["net"]:
            by_net[p["net"]].append(uid)
            for k in roots:
                anchors[k].add(p["net"])
        else:
            for k in roots:
                nc[k].add(uid)
    nets_report, opens = {}, []
    for name, uids in sorted(by_net.items()):
        groups = defaultdict(list)
        for uid in uids:
            for k in terminals[uid]["roots"]:
                groups[k].append(uid)
        absent = [uid for uid in uids if not terminals[uid]["complete"]]
        good = len(groups) == 1 and not absent
        nets_report[name] = dict(count=len(uids), groups={str(k): ids for k,ids in sorted(groups.items())},
                                 incomplete=absent, connected=good)
        if not good:
            opens.append(name)
            failures.append(dict(code="open" if uids else "no_terminal",
                                 message="端点未全部连通或接铜不完整" if uids else "声明的网没有物理端点",
                                 net=name, **nets_report[name]))
    bypass(ties, terminals, copper.graph, failures)
    return terminals, anchors, nc, nets_report, opens


def name_islands(copper, anchors, nc, drills, contacts, failures):
    """Labels only attribute images already connected through the graph."""
    holes, expectations = [], defaultdict(set)
    for d, nodes in zip(drills, contacts):
        if not d["plated"]:
            continue
        k = copper.graph.root(nodes[0]) if nodes else None
        if k is not None and d["net"]:
            expectations[k].add(d["net"])
        if k is None or (d["net"] and d["net"] not in anchors[k]):
            holes.append(d["expected"])
            failures.append(dict(code="orphan_hole", message="孔壁未接到预期网的实铜端点",
                                 drill=d["expected"], net=d["net"], xy=d["xy"], root=k))
    shorts = []
    owners = {}
    for k in sorted(set(anchors) | set(nc) | set(expectations)):
        names = anchors[k] | expectations[k]
        if len(names) + len(nc[k]) > 1:
            conflict = dict(root=k, nets=sorted(names), no_net_pads=sorted(nc[k]),
                            anchored=sorted(anchors[k]), plated_nets=sorted(expectations[k]))
            shorts.append(conflict)
            failures.append(dict(code="short", message="扣钻实铜跨网或连接独立无网盘", **conflict))
        elif len(anchors[k]) == 1:
            owners[k] = next(iter(anchors[k]))
    for piece in copper.pieces:
        k = copper.graph.root(piece["id"])
        piece.update(root=k, net=owners.get(k, ""))
    for k, row in copper.partial:
        roots = {copper.graph.root(j) for j in contacts[k]+row["partial"]}
        row["possible_nets"] = sorted({n for r in roots for n in anchors.get(r, ())})
        row["possible_nc"] = sorted({uid for r in roots for uid in nc.get(r, ())})
    return shorts, holes


def zones(board, copper, anchors, failures):
    rows, missing = [], []
    planned = board.get("zones", [])
    fills = board.get("fills", [])
    indices = defaultdict(list)
    for i, fill in enumerate(fills):
        if "zone_index" in fill:
            zone_id = fill["zone_index"]
            if not 0 <= zone_id < len(planned):
                raise ValueError("metal: zone index")
            if any(planned[zone_id][k] != fill[k] for k in ("net", "layer")):
                raise ValueError("metal: mismatched zone identity")
            indices[zone_id].append((i, fill))
        elif planned:
            raise ValueError("metal: missing fill-to-zone reference")
    for k, zone in enumerate(planned):
        # The nominal zone envelope never supplies copper. Record a physical
        # positive-area witness for each intended fill, never its whole area.
        items = indices.get(k) or [(None, zone)]
        witnesses = []
        for index, item in items:
            g = as_polygon(item)
            point = g.representative_point()
            l = item["layer"]
            ids = sorted(copper.offset[l]+int(i)
                         for i in copper.index[l].query(point, predicate="within"))
            def expected(i):
                return item["net"] in anchors.get(copper.pieces[i]["root"], ())
            linked = next((i for i in ids if expected(i)), None)
            if linked is None:
                linked = next((i for i in copper.contacts(l, g) if expected(i)), None)
            if linked is not None:
                witnesses.append(dict(fill=index, node=linked,
                                      unique=bool(copper.pieces[linked]["net"])))
            else:
                missing.append(index)
                failures.append(dict(code="unreached_fill", message="预期铜区未找到同层同网实铜接入",
                                     zone=k, fill=index, net=item["net"], layer=l))
        rows.append(dict(zone=k, net=zone["net"], layer=zone["layer"], samples=len(items),
                         source="fills" if k in indices else "zone_envelope", witnesses=witnesses,
                         reached=bool(witnesses)))
    return rows, missing


def track_witnesses(copper, tracks, tools, drills, anchors, failures):
    """Test attribution independently. A plotted line cannot electrically join islands here."""
    from .decode import _stroke
    missing, ambiguous, no_material, checked = [], [], [], 0
    bores = sh.STRtree(tools)
    for layer, tree in copper.index.items():
        rows = [t for t in tracks if t["layer"] == layer and t["net"]]
        if not rows:
            continue
        checked += len(rows)
        offset = copper.offset[layer]
        points = sh.points(np.array([[t["a"], t["b"]] for t in rows]).mean(axis=1))
        i, j = tree.query(points)
        matched = sh.contains(tree.geometries[j], points[i])
        ok = {int(a) for a,b in zip(i[matched], j[matched])
              if copper.pieces[offset + int(b)]["net"] == rows[a]["net"]}
        for k, t in enumerate(rows):
            if k in ok:
                continue
            # A land or via may have consumed the entire plotted segment.
            # Resolve through the actual stroke, then test full bore containment.
            g = _stroke(t["a"], t["b"], t["w"])
            ids = list(copper.contacts(layer, g))
            record = dict(layer=layer, track=t["model_id"], plotted=t["id"], net=t["net"])
            if any(copper.pieces[v]["net"] == t["net"] for v in ids):
                continue
            # A short may join every expected terminal, making the island
            # ambiguous, not disconnected. Preserve the contact evidence.
            nets = set().union(*(anchors.get(copper.pieces[v]["root"], ()) for v in ids))
            if t["net"] in nets:
                ambiguous.append(dict(record, nodes=ids, anchored=sorted(nets)))
                continue
            holes = [drills[ix]["expected"] for ix in bores.query(g, predicate="covered_by")
                     if drills[ix]["plated"] and drills[ix]["net"] == t["net"]
                     and drills[ix]["lo"] <= layer <= drills[ix]["hi"]]
            if not ids and holes:
                no_material.append(dict(record, drills=holes))
            else:
                missing.append(dict(record, nodes=ids, actual=sorted(nets)))
    if missing:
        failures.append(dict(code="track_owner", message="实导走线未接到预期网的有名实铜",
                             count=len(missing), sample=missing[0], detail="tracks.unmatched"))
    return dict(checked=checked, unmatched=missing, ambiguous=ambiguous, fully_bored=no_material)


def inspect(board, images, tools, drills, ties, failures, tracks=()):
    partition(images, ties, failures)
    copper = Copper(images)
    links = copper.plate(tools, drills, failures)
    terminals, anchors, nc, nets, opens = anchor(board, copper, ties, failures)
    shorts, orphan_holes = name_islands(copper, anchors, nc, drills, links, failures)
    areas, missing = zones(board, copper, anchors, failures)
    attribution = track_witnesses(copper, tracks, tools, drills, anchors, failures)
    multi = [n for n in nets.values() if n["count"] >= 2]
    summary = dict(connected=sum(n["connected"] for n in multi), multi=len(multi),
                   single=sum(n["count"] == 1 for n in nets.values()), opens=len(opens),
                   shorts=len(shorts), named_pads=sum(n["count"] for n in nets.values()),
                   named_copper=sum(bool(o["net"]) for o in copper.pieces),
                   anonymous_copper=sum(not o["net"] for o in copper.pieces),
                   zones=len(areas), unreached_zones=sum(not z["reached"] for z in areas),
                   unreached_fills=len(missing), drills=len(drills),
                   plated=sum(d["plated"] for d in drills), orphan_holes=len(orphan_holes),
                   incomplete_walls=len(copper.partial),
                   track_owner_errors=len(attribution["unmatched"]),
                   track_owner_ambiguous=len(attribution["ambiguous"]),
                   tracks_fully_bored=len(attribution["fully_bored"]),
                   ties=len(ties), isolated_ties=sum(t["isolated_after_cut"] for t in ties),
                   bypasses=sum(t["bypass"] for t in ties))
    return copper.pieces, dict(summary=summary, terminals=terminals, nets=nets,
                               opens=opens, shorts=shorts, ties=ties, zones=areas,
                               orphan_holes=orphan_holes, tracks=attribution)
