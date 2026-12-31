"""Generic geometry review. Physical connectivity is derived only from CAM."""
from collections import defaultdict
from itertools import combinations
import math
from pathlib import Path
import re

import shapely as sh

from .discovery import discover, number, parse, mm
from .plots import require, _stroke


def ground(net):
    return bool(re.fullmatch(r"(?i)(?:[ADPCS]?GND\d*|VSS\d*|0V|GROUND)", net))


def outline(plot):
    lines = [sh.LineString(points) for points, *_ in plot.lines]
    if not lines:
        require(plot.regions, "missing profile")
        return plot.image
    rings = sh.line_merge(sh.union_all(lines))
    area = sh.Polygon()
    for ring in sh.get_parts(rings):
        require(ring.is_ring, "open profile")
        area = area.symmetric_difference(sh.Polygon(ring))
    require(area.is_valid and area.area, "profile")
    return area


class Copper:
    """One graph node per island after removing all drills. Only barrels join layers."""
    def __init__(self, b, summary):
        self.b = b
        self.summary = summary
        layers = range(1, b.depth+1)
        bores = [_stroke(a, c, d) for a, c, d, plated in b.holes]
        cut = sh.union_all(bores)
        self.shapes = []
        self.layer = []
        self.index = {}
        self.nodes = {}
        for n in layers:
            image = b.plots[f"L{n}"].image.difference(cut)
            islands = [g for g in sh.get_parts(image) if g.area > 0]
            self.nodes[n] = list(range(len(self.shapes), len(self.shapes)+len(islands)))
            self.shapes.extend(islands)
            self.layer.extend([n]*len(islands))
            self.index[n] = sh.STRtree(islands)
        summary["islands"] = len(self.shapes)
        if not self.shapes:
            b.issue("EMPTY_COPPER", True)
        self.parents = list(range(len(self.shapes)))
        self.barrels = []
        self.seeds = defaultdict(set)
        self.labels = defaultdict(set)
        self.by_net = defaultdict(set)
        for n in layers:
            for i in self.nodes[n]:
                for j in self.hits(n, self.shapes[i]):
                    self.join(i, j)
        for bore, (a, c, d, plated) in zip(bores, b.holes):
            if not plated:
                continue
            point = tuple((x+y)/2 for x, y in zip(a, c))
            hits = [i for n in layers for i in self.hits(n, bore)
                    if self.shapes[i].intersection(bore.boundary).length > 1e-6]
            for i in hits[1:]:
                self.join(i, hits[0])
            self.barrels.append((point, hits))
        for (r, pin), (point, side, net) in b.pads.items():
            if side == "*":
                hits = self.barrel(point)
            else:
                hits = self.hits(1 if side == "T" else b.depth, sh.Point(point))
            if not hits:
                b.issue("OPEN", ref=r, pin=pin, net=net, xy=point)
            for i in hits:
                self.seed(i, net)
        for pt, net in b.vias:
            hits = self.barrel(pt)
            if not hits:
                b.issue("OPEN", via=pt, net=net)
            for i in hits:
                self.seed(i, net)
        for n in layers:
            for pt, flash, attrs in b.plots[f"L{n}"].flashes:
                if attrs.get("N") and attrs["N"] != "N/C":
                    for i in self.hits(n, flash):
                        if self.shapes[i].intersection(flash).area > 0:
                            self.seed(i, attrs["N"])
        for net, roots in self.by_net.items():
            if len(roots) > 1:
                b.issue("OPEN", net=net, components=len(roots))
        for root, labels in self.labels.items():
            if len(labels) > 1:
                b.issue("SHORT", nets=sorted(labels), component=root)
        summary["connected_components"] = len({self.find(i) for i in self.parents})
        summary["nets"] = len(self.by_net)
        unlabelled = [i for i in range(len(self.shapes)) if not self.net(i)]
        if unlabelled:
            b.issue("UNASSIGNED_COPPER", True, count=len(unlabelled))

    def hits(self, n, shape):
        return [self.nodes[n][i] for i in self.index[n].query(shape, predicate="intersects")]

    def barrel(self, pt):
        return [node for point, hits in self.barrels if math.dist(point, pt) <= .002 for node in hits]

    def find(self, i):
        while self.parents[i] != i:
            self.parents[i] = self.parents[self.parents[i]]
            i = self.parents[i]
        return i

    def join(self, i, j):
        self.parents[self.find(i)] = self.find(j)

    def seed(self, i, net):
        if net:
            root = self.find(i)
            self.labels[root].add(net)
            self.by_net[net].add(root)

    def net(self, i):
        return self.labels[self.find(i)]

    def gaps(self):
        b = self.b
        if "edge" in b.plots and self.shapes:
            try:
                area = outline(b.plots["edge"])
                self.summary["bounds_mm"] = area.bounds
                edge = min(g.distance(area.boundary) if area.covers(g) else 0 for g in self.shapes)
                self.summary["edge_mm"] = edge
                if edge < .25-1e-7:
                    b.issue("EDGE", mm=edge)
            except ValueError as exc:
                b.issue("PROFILE_UNKNOWN", True, reason=str(exc))
        else:
            b.issue("NO_EDGE", True)
        minimum = None
        for n, ids in self.nodes.items():
            grouped = defaultdict(list)
            for i in ids:
                labels = self.net(i)
                if len(labels) == 1:
                    grouped[next(iter(labels))].append(self.shapes[i])
            for a, c in combinations(grouped, 2):
                d = min(u.distance(v) for u in grouped[a] for v in grouped[c])
                minimum = min(minimum, d) if minimum is not None else d
                if d < .15-1e-7:
                    b.issue("CLEARANCE", nets=[a, c], layer=n, mm=d)
        self.summary["clearance_mm"] = minimum

    def returns(self):
        b = self.b
        grounds, signals = [], []
        plated_pads = [pt for pt, side, net in b.pads.values() if side == "*"]
        for point, hits in self.barrels:
            if any(math.dist(point, pt) <= .002 for pt in plated_pads):
                continue
            labels = self.net(hits[0]) if hits else set()
            if len({self.layer[i] for i in hits}) < 2:
                b.issue("OPEN", via=point, reason="missing interlayer connection")
                continue
            if len(labels) == 1:
                name = next(iter(labels))
                if ground(name):
                    grounds.append(point)
                else:
                    signals.append((point, name))
        distances = []
        for pt, name in signals:
            nearest = min((math.dist(pt, g) for g in grounds), default=None)
            distances.append(dict(xy=pt, net=name, mm=nearest))
            if nearest is None or nearest > 2+1e-7:
                b.issue("RETURN_VIA", xy=pt, net=name, mm=nearest, limit_mm=2,
                        basis="全部非地换层过孔（含电源）到最近实连地过孔的中心距，按默认几何规则筛查")
        self.summary["returns"] = distances
        if b.depth < 3 or any(len(labels) > 1 for labels in self.labels.values()):
            return
        planes = {}
        for n, ids in self.nodes.items():
            planes[n] = sh.union_all([self.shapes[i] for i in ids if len(self.net(i)) == 1
                                      and ground(next(iter(self.net(i))))])
        count = 0
        for n in self.nodes:
            for idx, (pts, width, _) in enumerate(b.plots[f"L{n}"].lines, 1):
                path = sh.LineString(pts)
                for i in self.hits(n, path):
                    labels = self.net(i)
                    if len(labels) != 1:
                        continue
                    name = next(iter(labels))
                    if ground(name):
                        continue
                    projection = path.intersection(self.shapes[i])
                    # Exclude local signal via antipads only on that same net.
                    for pt, net in signals:
                        if net == name and path.distance(sh.Point(pt)) < .002:
                            projection = projection.difference(sh.Point(pt).buffer(.7))
                    if projection.length < 1e-7:
                        continue
                    count += 1
                    gap = min(projection.difference(planes[j]).length for j in (n-1, n+1) if j in planes)
                    if gap > .001:
                        b.issue("REFERENCE_GAP", track=f"L{n}:{idx}", net=name, mm=gap)
        self.summary["reference_segments"] = count
        if not count and signals:
            b.issue("REFERENCE_UNKNOWN", True)


def assembly(b, summary):
    pads = defaultdict(list)
    for (r, pin), (point, s, net) in b.pads.items():
        pads[r].append((pin, point, s))
    if "bom" not in b.tables or not b.bom:
        b.issue("NO_BOM", True)
    if "pnp" not in b.tables:
        b.issue("NO_PNP", True)
    for r in b.poses:
        native_attrs = b.refs[r]["native"][2]
        if native_attrs.get("Add into BOM") == "no" and r not in b.bom:
            # The native placement export can contain non-assembly PCB features.
            b.bom[r] = False
            b.pnp.pop(r, None)
    if b.bom and "pnp" in b.tables:
        for r in sorted(b.bom.keys() | b.pnp.keys()):
            if (r in b.pnp) != b.bom.get(r, False):
                b.issue("PNP_MISMATCH", ref=r)
            if r not in pads:
                b.issue("NO_PADS", True, ref=r)
        for r in pads.keys() - b.bom.keys():
            b.issue("FIT_UNKNOWN", True, ref=r)
    for r, (xy, s, rotation) in b.pnp.items():
        terminals = pads[r]
        if r in b.poses:
            origin, face, angle = b.poses[r]
            row = b.refs[r]["pnp"]
            anchor = (mm(row["refx"]), mm(row["refy"])) if "refx" in row and "refy" in row else xy
            if math.dist(anchor, origin) > .02 or s != face or (rotation is not None
                    and abs(math.remainder(rotation-angle, 360)) > .02):
                b.issue("PNP_POSITION", ref=r)
        if terminals:
            points = sh.MultiPoint([pt for _, pt, _ in terminals])
            if any(side not in (s, "*") for _, _, side in terminals):
                b.issue("PNP_SIDE", ref=r)
            if points.envelope.distance(sh.Point(xy)) > .5:
                b.issue("PNP_POSITION", ref=r)
    for face in ("T", "B"):
        silk, mask, paste = [b.plots.get(k+face) for k in ("silk", "mask", "paste")]
        for layer, plot in (("mask", mask), ("paste", paste), ("silk", silk)):
            if plot is None:
                b.issue("LAYER_MISSING", True, layer=layer+face, side=face)
        if silk:
            for label, plot in (("SILK_MASK", mask), ("SILK_PASTE", paste)):
                if plot:
                    overlap = silk.image.intersection(plot.image)
                    if not overlap.is_empty:
                        b.issue(label, side=face, bounds=overlap.bounds, mm2=overlap.area)
        if not paste:
            continue
        windows = list(sh.get_parts(paste.image))
        summary["paste_"+face] = len(windows)
        used = {}
        for r, terminals in pads.items():
            for pin, point, s in terminals:
                if s != face:
                    continue
                p = sh.Point(point)
                hits = [i for i, g in enumerate(windows) if g.covers(p)]
                if not hits and b.bom.get(r):
                    b.issue("PASTE_MISSING", ref=r, pin=pin, side=s)
                if hits and b.bom.get(r) is False:
                    b.issue("PASTE_EXTRA", ref=r, pin=pin, side=s)
                for i in hits:
                    if i in used:
                        b.issue("PASTE_SHARED", refs=[used[i], [r,pin]], side=s)
                    used[i] = [r, pin]
                if mask and not mask.image.covers(p):
                    b.issue("MASK_MISSING", ref=r, pin=pin, side=s)
        if pads and b.bom:
            for i, g in enumerate(windows):
                if i not in used:
                    b.issue("PASTE_EXTRA", side=face, bounds=g.bounds)


def result(b, summary, full=False):
    status = "fail" if any(i["status"] == "fail" for i in b.issues) else "unknown" if b.issues else "pass"
    report = dict(status=status, issues=b.issues, summary=summary, release=False,
                  complete=not any(i["status"] == "unknown" for i in b.issues),
                  scope="仅核提供的文件、名义几何或指定改版锁。未核公差、实物、电性能和原生重开。")
    if full:
        report.update(sources=b.sources, tracks=b.tracks,
                      pads=[dict(ref=r, pin=p, xy=xy, side=s, net=n) for (r,p),(xy,s,n) in b.pads.items()])
    return report


def inspect(b, full=False):
    summary = dict(layers=b.depth or len(b.stack), native=bool(b.native), pads=len(b.pads),
                   holes=len(b.holes), tracks=len(b.tracks), fitted=sum(b.bom.values()),
                   limits_mm=dict(clearance=.15, edge=.25, return_via=2, antipad_exclusion=.7))
    if not b.plots:
        b.issue("NO_CAM", True)
    else:
        if not b.pads:
            b.issue("NO_TERMINALS", True)
        if not (b.expected or b.native or "pads" in b.tables):
            b.issue("NO_NETLIST", True)
        if not b.drilled:
            b.issue("NO_DRILL", True)
        if b.drill_unknown:
            b.issue("DRILL_UNKNOWN", True)
        if b.depth < 2 or any(f"L{n}" not in b.plots for n in range(1, b.depth+1)):
            b.issue("INCOMPLETE_STACK", True)
        elif b.drilled and not b.drill_unknown and not any(i["code"] == "STACK_MISMATCH" for i in b.issues):
            copper = Copper(b, summary)
            copper.gaps()
            copper.returns()
        assembly(b, summary)
    return result(b, summary, full)



def changes(a, b):
    delta = {}
    for category in ("refs", "tracks", "other"):
        old, new = getattr(a, category), getattr(b, category)
        delta[category] = sorted(k for k in old.keys() | new.keys() if old.get(k) != new.get(k))
    return delta


def locked_image(board, row):
    """Footprint of this stroke after clear regions, holes and overlay operations."""
    plot = board.plots.get("L"+str(row["layer"]))
    if not plot:
        return None, []
    zone = sh.LineString(row["points"]).buffer(row["width"]/2)
    holes = [h for h in board.holes if _stroke(*h[:3]).intersects(zone)]
    return plot.image.intersection(zone), holes


def changed_image(a, b, uid):
    row = a.tracks[uid]
    old, before = locked_image(a, row)
    new, after = locked_image(b, row)
    if old is None or new is None:
        return old is not new
    return before != after or not old.equals(new)


def guard(a, b, spec):
    require(isinstance(spec, dict) and spec and set(spec) <= {"refs","tracks","allow","contacts"}
            and all(isinstance(v, list) for v in spec.values()), "invalid lock contract")
    delta = changes(a, b)
    for side, board in (("parent", a), ("child", b)):
        if not board.refs and not board.tracks:
            b.issue("EMPTY_REVISION", True, revision=side)
    b.issues.extend(dict(i, revision="parent") for i in a.issues)
    if bool(a.native) != bool(b.native) or bool(a.plots) != bool(b.plots):
        b.issue("INCOMPATIBLE_INPUTS", True)

    def text(x):
        require(isinstance(x, str) and x.strip(), "nonempty ID required")
        return x

    for ref in spec.get("refs", []):
        if text(ref) not in a.refs or ref in delta["refs"]:
            b.issue("LOCK_REF", ref=ref)
    for lock in spec.get("tracks", []):
        if isinstance(lock, str):
            ids = [text(lock)] if lock in a.tracks else []
        else:
            require(isinstance(lock, dict) and set(lock) == {"layer","start","end"}
                    and type(lock["layer"]) is int and lock["layer"] > 0, "invalid segment")
            points = [lock[k] for k in ("start","end")]
            require(all(isinstance(p, list) and len(p) == 2 for p in points), "segment endpoints")
            pts = [tuple(map(number,p)) for p in points]
            ids = [uid for uid, row in a.tracks.items() if row["layer"] == lock["layer"]
                   and any(all(math.dist(p,q) < .00001 for p,q in zip(pts, seq))
                           for seq in ([row["points"][0], row["points"][-1]],
                                       [row["points"][-1], row["points"][0]]))]
        if len(ids) != 1 or ids[0] in delta["tracks"] or changed_image(a,b,ids[0]):
            b.issue("LOCK_TRACK", target=lock, ids=ids)
    if "allow" in spec:
        allowed = {text(v) for v in spec["allow"]}
        for uid in allowed:
            require(sum(uid in getattr(a,k) or uid in getattr(b,k) for k in delta) <= 1,
                    "ambiguous allow ID " + uid)
        for category, ids in delta.items():
            unexpected = sorted(set(ids)-allowed)
            if unexpected:
                b.issue("UNAUTHORIZED", category=category, ids=unexpected)
    fixture = []
    for c in spec.get("contacts", []):
        require(isinstance(c, dict) and set(c) == {"ref","pin","max_mm"}, "contact contract")
        key = text(c["ref"]), text(c["pin"])
        limit = number(c["max_mm"])
        require(limit >= 0, "contact threshold")
        before, after = a.pads.get(key), b.pads.get(key)
        d = math.dist(before[0], after[0]) if before and after else None
        if d is None or d > limit+1e-8 or before[1:] != after[1:]:
            b.issue("FIXTURE_DISABLED", ref=key[0], pin=key[1], mm=d, limit=limit)
        fixture.append(dict(ref=key[0], pin=key[1], mm=d))
    require("allow" in spec or any(spec.values()), "empty protection")
    return result(b, dict(changes=delta, contacts=fixture,
                          old_fixture_disabled=any(i["code"] == "FIXTURE_DISABLED" for i in b.issues)))


def review(args):
    a = discover(args.input)
    if args.action == "inspect":
        return inspect(a, args.full)
    b = discover(args.other)
    if args.action == "guard":
        return guard(a, b, parse(Path(args.locks).read_text(encoding="utf-8-sig")))
    delta = changes(a, b)
    parent, child = inspect(a, args.full), inspect(b, args.full)
    b.issues = list(b.issues) + [dict(i, revision="parent") for i in a.issues]
    output = result(b, dict(changes=delta))
    output.update(parent=parent, child=child)
    return output

