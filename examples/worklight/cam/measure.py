"""将工位灯的逐盘要求叠到实际图元上。规划坐标仅用于识别和复核，不补画铜、孔或窗口。"""
from collections import Counter, defaultdict
from itertools import combinations
import json
from math import dist, hypot
from pathlib import Path

from shapely import LineString, Point, box, get_parts, union_all
from shapely.ops import nearest_points

from artwork import GRID, SAG, digest, need, unpack


LAYERS = ("GTL", "GBL")
NP_RULE = {
    "J1.NP1": ("J1.A1+B12", "J1.A4+B9"),
    "J1.NP2": ("J1.B1+A12", "J1.B4+A9"),
}
CASES = ("WP", "WPT", "WM", "WU", "WD")
TINY = 1e-10   # 仅防浮点舍入，对标判据不使用图元定位阈值或绘图格
MAP = .010     # 只用于建立一对一候选，差值另核
SHAPES = {"circle": ("C",), "oval": ("O",), "rect": ("R",)}


def intent(case):
    raw = Path(__file__).with_name("intent.json").read_bytes()
    need(digest(raw) == "b06b2d440727fb95b38757fc7afad36769bbd20f79d6c6d7f759ac0407551d79", "几何预期摘要不匹配")
    doc = json.loads(raw)
    ref = doc["WPT" if case in ("WP", "WPT") else "WM"]
    if case == "WP":
        moved = ("S1", "D3", "D4")
        for name, pad in ref["pads"].items():
            if name.split(".")[0] in moved:
                pad["copper"][0] -= .25
        boxes = [ref["bodies"][name] for name in moved]
        boxes.extend(a["bounds"] for a in ref["silk"].values() if a["ref"] in moved)
        for bounds in boxes:
            bounds[0] -= .25
            bounds[2] -= .25
    if case in ("WD", "WU"):
        for name in doc["WD_no_paste"]:
            ref["pads"][name]["paste"] = None
    return ref, doc["WD_no_paste"]


def near(a, b):
    """两段投影到较长段的单位轴上。重合长度与两端横向偏移均以毫米计。"""
    if a.length < b.length:
        a, b = b, a
    (x, y), (x1, y1) = a.coords
    ux, uy = (x1-x)/a.length, (y1-y)/a.length
    (s, t), (p, q) = sorted(((i-x)*ux+(j-y)*uy, (j-y)*ux-(i-x)*uy) for i, j in b.coords)
    sine = abs(q-t)/b.length
    lo, hi = max(s, 0.), min(p, a.length)
    if hi-lo <= 1e-12 or sine > .01 + 1e-13 or p == s:
        return
    lateral = [abs(t+(z-s)*(q-t)/(p-s)) for z in (lo, hi)]
    exact = max(lateral) < 1e-12 and sine < 1e-12
    if exact or (hi-lo > .000020 + 1e-13 and max(lateral) <= .000020 + 1e-13):
        return {"kind": "overlap" if exact else "near", "length": hi-lo,
                "lateral": lateral, "sine": sine}


def edge(geo, radius=0):
    x0, y0, x1, y1 = geo.bounds
    return min(x0, y0, 58-x1, 34-y1)-radius


def match(ops, xy):
    return [op for op in ops if dist(op.xywh[:2], xy) <= MAP]


def delta(actual, target):
    return [a-b for a,b in zip(actual,target,strict=True)]


def rim(flash, drill):
    """长圆盘中心线到钻轴两个端点的最大距离，包含偏心及两个圆端。"""
    need(flash.kind in ("O", "C"), "孔环外盘不是圆或长圆")
    return flash.radius-drill.radius-max(flash.core.distance(Point(pt)) for pt in drill.core.coords)


def geometry_gap(a, b):
    x, y = nearest_points(a, b)
    return {"gap": x.distance(y), "a": list(x.coords[0]), "b": list(y.coords[0])}


def extrema(values):
    return min(values, key=lambda row: row["gap"], default=None)


class Board:
    def __init__(self, case, blob):
        self.case = case
        self.ref, self.seven = intent(case)
        self.expected = self.ref["pads"]
        self.plots, self.tables, inventory = unpack(blob)
        self.events = []
        self.r = {"case": case, "gerber_sha256": digest(blob), "members": inventory,
                  "layers": {k:p.summary() for k,p in self.plots.items()}, "events": self.events}
        self.flashes, self.table, self.vias, self.drill, self.metal = {}, {}, {}, {}, {}
        self.outline()
        self.read_drill()
        self.index_lands()
        self.check_holes()
        self.connect()
        self.surface()
        self.silk()

    def risk(self, code, item, **data):
        self.events.append(dict(code=code, item=item, **data))

    def limit(self, code, item, value, threshold):
        if value < threshold - TINY:
            self.risk(code, item, value=value, limit=threshold, margin=value-threshold)
        return {"value": value, "limit": threshold, "margin": value-threshold}

    def outline(self):
        frame = self.plots["GKO"]
        edges = [op.core for op in frame.strokes]
        union = union_all(edges)
        boundary = box(0, 0, 58, 34).boundary
        ok = (len(frame.ops) == len(edges) == 4 and union.equals(boundary)
              and abs(sum(e.length for e in edges)-184) < TINY)
        self.r["outline"] = {"closed_rectangle": ok, "segments": [list(e.coords) for e in edges]}
        if not ok:
            self.risk("OUTLINE", "GKO")
        overlap = []
        for layer in LAYERS:
            for a, b in combinations(self.plots[layer].strokes, 2):
                if result := near(a.core, b.core):
                    overlap.append({"layer": layer, "lines": [a.line,b.line], **result})
        if overlap:
            self.risk("DUPLICATE_AXIS", "copper", count=len(overlap))
        self.r["axes"] = {"overlaps": overlap, "counts": {l:len(self.plots[l].strokes) for l in LAYERS},
                          "length": {l:sum(op.core.length for op in self.plots[l].strokes) for l in LAYERS}}

    def read_drill(self):
        for key in ("PTH_Through","NPTH_Through"):
            if key not in self.tables:
                self.risk("MISSING_DRILL_TABLE",key)
        pth, npth = self.tables.get("PTH_Through",[]), self.tables.get("NPTH_Through",[])
        via_table = self.tables.get("PTH_Through_Via", [])
        self.r["drill_counts"] = {"PTH": len(pth), "NPTH": len(npth), "via_subset": len(via_table)}
        for name, spec in self.ref["holes"].items():
            hits = match(pth + npth, spec["xywh"][:2])
            if len(hits) != 1:
                self.risk("DRILL_COUNT", name, hits=len(hits))
                continue
            h = hits[0]
            self.drill[name] = h
            d = delta(h.xywh,spec["xywh"])
            if h.category != spec["type"]+"_Through" or h.kind != ("round" if spec["type"] == "NPTH" else "G85"):
                self.risk("DRILL_TYPE", name, layer=h.category, form=h.kind)
            if max(map(abs,d)) > GRID+TINY or (h.kind == "G85" and h.core.bounds[0] != h.core.bounds[2]):
                self.risk("DRILL_GEOMETRY", name, delta=d)
        assigned = {id(h) for h in self.drill.values()}
        remaining = [h for h in pth+npth if id(h) not in assigned]
        for i,h in enumerate(remaining, 1):
            key = "V"+str(i)
            self.drill[key] = h
            self.vias[key] = h
            if h.category != "PTH_Through" or h.kind != "round":
                self.risk("UNEXPECTED_DRILL", key, **h.data())
        if Counter(tuple(v.xywh) for v in remaining) != Counter(tuple(v.xywh) for v in via_table):
            self.risk("VIA_TABLE", "PTH_Through_Via")
        self.cut = union_all([h.geo for h in pth+npth])
        self.r["drills"] = {k:{**h.data(), "plating": h.category, "ends": list(h.core.coords),
                               "delta": delta(h.xywh,self.ref["holes"][k]["xywh"]) if k in self.ref["holes"] else None}
                             for k,h in self.drill.items()}

    def windows(self, layer):
        spec = {}
        for name,pad in self.expected.items():
            if layer in ("GBS","GBL") and not pad["both"]:
                continue
            sizes = pad["copper"][2:] if layer in LAYERS else pad["mask"] if layer.endswith("S") else pad["paste"]
            if sizes is None:
                continue
            kinds = SHAPES[pad["shape"]]
            if layer.endswith("S") and pad["shape"] == "rect":
                kinds = ("R","RoundRect")
            spec[name] = (pad["copper"][:2]+sizes, kinds)
        if layer.endswith("S"):
            for name in NP_RULE:
                hole = self.ref["holes"][name]
                spec[name] = (hole["xywh"][:2]+hole["mask"], ("C","region"))
        if layer in LAYERS:
            for key,h in self.vias.items():
                spec[key] = (h.xywh[:2], ("C",))
        return spec

    def index_lands(self):
        self.r["lands"] = {}
        for layer in (*LAYERS,"GTS","GBS","GTP"):
            plot = self.plots[layer]
            opened = list(plot.flashes)
            if layer in ("GTS","GBS"):
                opened.extend(o for o in plot.ops if o.dark and o.kind == "region")
            if layer not in LAYERS and len(plot.ops) != len(opened):
                self.risk("WINDOW_NON_FLASH", layer)
            index, rows = {}, {}
            used = set()
            spec = self.windows(layer)
            for key,(target,kinds) in spec.items():
                hits = match(opened,target[:2])
                if len(hits) != 1 or id(hits[0]) in used:
                    code = "MISSING_PASTE" if layer == "GTP" and not hits else "FLASH_COUNT"
                    self.risk(code, key, layer=layer, hits=len(hits))
                    continue
                f = hits[0]
                index[key] = f
                used.add(id(f))
                d = delta(f.xywh[:len(target)],target)
                rows[key] = {**f.data(), "delta": d}
                if f.kind not in kinds or max(map(abs,d)) > GRID+TINY:
                    self.risk("FLASH_SHAPE", key, layer=layer, delta=d, kind=f.kind)
                if f.kind == "RoundRect" and abs(f.radius-.04) > GRID+TINY:
                    self.risk("MASK_RADIUS", key, layer=layer, radius=f.radius)
                if key in NP_RULE and key in self.drill:
                    h = self.drill[key]
                    need(h.core.geom_type=="Point","定位孔非圆孔")
                    if f.kind=="C":
                        eccentric = h.core.distance(f.core)
                        rmin,rmax,count = f.radius-eccentric,f.radius+eccentric,None
                    elif f.geo.geom_type=="Polygon" and not f.geo.interiors and f.geo.contains(h.core):
                        rmin = h.core.distance(f.geo.boundary)
                        rmax = max(h.core.distance(Point(pt)) for pt in f.geo.exterior.coords)
                        count = len(f.geo.exterior.coords)-1
                    else:
                        self.risk("NP_MASK_FORM",key,layer=layer)
                        continue
                    rows[key]["radial"] = {"edges":count,"r_min":rmin,"r_max":rmax,
                        "max_expansion":rmax-h.radius,"max_radius_delta":rmax-.34,
                        "min_radius_delta":rmin-.34,
                        "min_expansion":self.limit("NP_MASK_EXPANSION",[key,layer],rmin-h.radius,.04)}
                if f.geo.difference(plot.image).area > TINY:
                    self.risk("FLASH_ERASED", key, layer=layer)
            extra = [f.data() for f in opened if id(f) not in used]
            if extra:
                self.risk("EXTRA_FLASH", layer, flashes=extra)
            self.flashes[layer] = index
            self.r["lands"][layer] = rows
        for key in self.vias.keys() & self.flashes["GTL"].keys() & self.flashes["GBL"].keys():
            if self.flashes["GTL"][key].xywh != self.flashes["GBL"][key].xywh:
                self.risk("VIA_LAYER_DELTA",key)

    def check_holes(self):
        pairs = []
        for (ka,a),(kb,b) in combinations(self.drill.items(),2):
            gap = a.gap(b)
            pairs.append({"gap": gap, "holes": [ka,kb]})
            self.limit("DRILL_SPACE",[ka,kb],gap,.30)
        self.r["hole_space"] = extrema(pairs)
        gaps, np, rings, edges = [], {}, {}, {}
        for key,h in self.drill.items():
            edges[key] = self.limit("DRILL_EDGE",key,edge(h.core,h.radius),.50)
            if key in NP_RULE:
                np[key] = {}
            for layer in LAYERS:
                plot = self.plots[layer]
                if key in NP_RULE:
                    for pad in NP_RULE[key]:
                        if layer == "GTL" and pad in self.flashes[layer]:
                            f = self.flashes[layer][pad]
                            np[key][pad] = self.limit("NP_LOCAL",[key,pad],h.gap(f),.20)
                    full = h.core.distance(plot.image)-h.radius
                    np[key][layer] = {"nearest_copper": full, "hole_cuts_mm2": h.geo.intersection(plot.image).area}
                    if full < .20-TINY:
                        self.risk("NP_COPPER",key,layer=layer,nearest=full)
                    # 仅扣掉特准的两枚矩形内铜。相邻走线、覆铜的外露部分仍按 0.25。
                    allowed = union_all([self.flashes[layer][k].geo for k in NP_RULE[key] if k in self.flashes[layer]])
                    rest = plot.image.difference(allowed)
                    if not rest.is_empty:
                        np[key][layer]["other"] = self.limit("NP_OTHER",[key,layer],h.core.distance(rest)-h.radius,.25)
                    tracks = []
                    for s in plot.strokes:
                        distance = h.gap(s)
                        if distance < .75:
                            tracks.append({"line":s.line, "ends":list(s.core.coords),"width":2*s.radius,
                                "gap":distance,
                                "vs_11_8_mil":self.limit("NP_TRACK",[key,layer,s.line],distance,.29972)})
                    np[key][layer]["nearby_tracks"] = tracks
                else:
                    f = self.flashes[layer].get(key)
                    if not f or f.kind not in ("O","C"):
                        self.risk("RING_ABSENT",key,layer=layer)
                    else:
                        rings.setdefault(key,{})[layer] = self.limit("RING",[key,layer],rim(f,h),.15)
                for name,f in self.flashes[layer].items():
                    if name == key or name in NP_RULE.get(key,()):
                        continue
                    gap = h.gap(f)
                    gaps.append({"hole":key, "layer":layer, "other":name, "gap":gap})
                    self.limit("DRILL_OTHER_PAD",[key,layer,name],gap,.25)
        self.r["hole_to_pad"] = extrema(gaps)
        self.r["J1_hole_to_pad"] = {k:extrema(v for v in gaps if v["hole"] == k) for k in self.ref["holes"]}
        self.r.update(hole_edge=edges, locators=np, annular=rings)
        for layer in LAYERS:
            self.metal[layer] = self.plots[layer].image.difference(self.cut)
            if self.metal[layer].is_empty:
                self.risk("EMPTY_COPPER",layer)
                continue
            self.r["layers"][layer].update(after_drill=self.metal[layer].area,
                edge=self.limit("COPPER_EDGE",layer,edge(self.metal[layer]),.50))
        padgaps = []
        for (ka,a),(kb,b) in combinations(self.flashes["GTL"].items(), 2):
            if ka not in self.expected or kb not in self.expected:
                continue
            gap = a.gap(b)
            padgaps.append({"pads": [ka,kb], "gap": gap})
            self.limit("PAD_SPACE",[ka,kb],gap,.15)
        self.r["pad_space"] = extrema(padgaps)
        # 区分器件盘与过孔铜环。过孔到器件盘的同、异网及开口复核在归网之后。

    def connect(self):
        # 切孔后重新分片，垂直连接必须在两面找到覆盖整圈孔壁的同一片铜。
        parts = {(l,i):p for l in LAYERS for i,p in enumerate(get_parts(self.metal[l])) if p.area > 0}
        link = {k:k for k in parts}

        def root(k):
            while k != link[k]:
                k = link[k]
            return k

        walls, junctions = {}, {}
        for key,h in self.drill.items():
            if h.category != "PTH_Through":
                continue
            by_layer = {}
            walls[key] = {}
            for layer in LAYERS:
                candidates = [k for k,p in parts.items() if k[0] == layer and
                              p.intersects(h.geo) and h.geo.boundary.difference(p.boundary).length < TINY]
                # 孔壁相交还须以完整外环复核，细线点接不能代替孔环。
                full = self.plots[layer].image.covers(h.geo)
                walls[key][layer] = {"pieces": [i for _,i in candidates], "complete": bool(full)}
                if len(candidates) == 1 and full:
                    by_layer[layer] = candidates[0]
                else:
                    self.risk("INCOMPLETE_WALL",key,layer=layer)
            if len(by_layer) == 2:
                a,b = (by_layer[l] for l in LAYERS)
                link[root(a)] = root(b)
                junctions[key] = a
        terminals, names, netmap = {}, defaultdict(list), defaultdict(list)
        for label, pad in self.expected.items():
            net = pad["net"]
            pieces = []
            for l in (LAYERS if pad["both"] else ("GTL",)):
                f = self.flashes[l].get(label)
                if f is None:
                    self.risk("PAD_NO_COPPER",label,layer=l)
                    continue
                target = f.geo
                if pad["both"] and label in self.drill:
                    target = target.difference(self.drill[label].geo)
                hits = [k for k,p in parts.items() if k[0] == l and p.intersects(target)
                        and p.intersection(target).area > TINY]
                if len(hits) != 1 or target.difference(self.metal[l]).area > TINY:
                    self.risk("PAD_CUT",label,layer=l,pieces=hits)
                pieces.extend(hits)
            roots = sorted(set(map(root,pieces)))
            if len(roots) != 1:
                self.risk("PAD_ROOT",label,roots=roots)
            for k in roots:
                names[k].append(label)
            netmap[net].append(label)
            terminals[label] = {"net": net,"pieces": pieces,"roots": roots}
        labels = {root(k):sorted({terminals[n]["net"] for n in names[root(k)]}) for k in parts}
        shorts = [{"root":k, "nets":v, "pads":names[k]} for k,v in labels.items() if len(v) > 1]
        nets, opens, isolated = {}, [], []
        for net,pads in netmap.items():
            roots = sorted({q for name in pads for q in terminals[name]["roots"]})
            nets[net] = {"pads": pads, "roots": roots}
            if len(roots) != 1 or any(len(terminals[k]["roots"]) != 1 for k in pads):
                opens.append(net)
            if net.startswith(("NC/","OPEN/")):
                k = pads[0]
                f = self.flashes["GTL"].get(k)
                if len(pads) == 1 and len(roots) == 1 and f:
                    members = [p for j,p in parts.items() if root(j) == roots[0]]
                    extra = union_all(members).symmetric_difference(f.geo).area
                    strokes = [o.line for o in self.plots["GTL"].strokes if o.geo.intersects(f.geo)]
                    if extra <= TINY and not strokes and len(members) == 1:
                        isolated.append(k)
                    else:
                        self.risk("ISOLATION",k,area_delta=extra,strokes=strokes)
                else:
                    self.risk("ISOLATION",k)
        orphans = [{"island":k,"area":p.area,"bounds":p.bounds} for k,p in parts.items() if not labels[root(k)]]
        for err in shorts:
            self.risk("SHORT",err["nets"],root=err["root"])
        for net in opens:
            self.risk("OPEN",net,**nets[net])
        if orphans:
            self.risk("UNLABELLED_COPPER","copper",pieces=orphans)
        multi = [net for net,pads in netmap.items() if len(pads) > 1]
        self.r["conduction"] = {
            "planes": {l:sum(k[0]==l for k in parts) for l in LAYERS},
            "islands": [{"id":k,"area":p.area,"root":root(k),"nets":labels[root(k)]} for k,p in parts.items()],
            "multi": len(multi), "connected": sum(k not in opens for k in multi),
            "terminals": terminals, "nets": nets, "opens": opens, "shorts": shorts,
            "walls": walls, "isolated": sorted(isolated), "orphan":orphans,
            "barrel_nets": {name:labels[root(k)] for name,k in junctions.items()},
        }
        comparisons = {"same":[], "different":[], "unassigned":[]}
        for via,h in self.vias.items():
            f = self.flashes["GTL"].get(via)
            if not f:
                continue
            nets_at_hole = self.r["conduction"]["barrel_nets"].get(via,[])
            for name,pad in self.expected.items():
                c = self.flashes["GTL"].get(name)
                w = self.flashes["GTS"].get(name)
                if not c or not w:
                    continue
                relation = ("unassigned" if len(nets_at_hole)!=1 else
                            "same" if nets_at_hole[0]==pad["net"] else "different")
                distance = f.gap(c)
                comparisons[relation].append({"gap":distance,"vs_component_benchmark":distance-.15,
                    "via":via,"pad":name,"via_nets":nets_at_hole,"pad_net":pad["net"],
                    "ring_to_mask":f.gap(w),"drill_to_mask":h.gap(w),"drill_to_pad":h.gap(c)})
        self.r["via_to_land"] = {k:{"nearest":extrema(v),
            "below_component_benchmark":[x for x in v if x["gap"]<.15-TINY]} for k,v in comparisons.items()}
        for layer in LAYERS:
            sep, foreign, strands = [], [], []
            local = [(k,p) for k,p in parts.items() if k[0] == layer]
            for (a,p),(b,q) in combinations(local,2):
                if root(a) == root(b):
                    continue
                gap = p.distance(q)
                if gap <= TINY:
                    self.risk("TOUCH",[a,b])
                if gap < .15-TINY:
                    self.risk("COPPER_SPACE",[a,b],gap=gap)
                sep.append({"gap":gap,"i":a,"j":b,"nets":[labels[root(a)],labels[root(b)]]})
            for key, h in self.drill.items():
                if key in NP_RULE:
                    continue
                for k,p in local:
                    if key in junctions and root(k) == root(junctions[key]):
                        continue
                    gap = h.core.distance(p)-h.radius
                    foreign.append({"hole":key,"other":k,"gap":gap})
                    self.limit("DRILL_OTHER_COPPER",[key,k],gap,.25)
            for s in self.plots[layer].strokes:
                hits = [k for k,p in local if p.intersects(s.geo) and p.intersection(s.geo).area > TINY]
                if len(hits) != 1:
                    self.risk("TRACK_CUT",[layer,s.line],parts=hits)
                strands.append({"line":s.line,"nets":[labels[root(k)] for k in hits],
                               "width":s.radius*2, "ends":list(s.core.coords)})
                if len(hits)==1 and len(labels[root(hits[0])])==1:
                    net=labels[root(hits[0])][0]
                    for holes in self.r.get("locators",{}).values():
                        for detail in holes[layer]["nearby_tracks"]:
                            if s.line==detail["line"]:
                                detail["net"]=net
                                detail["nearest_other_J1_pad"]=extrema(
                                    {"pad":pin,"gap":s.gap(f)} for pin,f in self.flashes[layer].items()
                                    if pin.startswith("J1.") and self.expected[pin]["net"]!=net)
            minimum = extrema(sep)
            if minimum:
                minimum.update(geometry_gap(parts[minimum["i"]],parts[minimum["j"]]))
            self.r["layers"][layer].update(copper_gap=minimum,hole_other=extrema(foreign),traces=strands)

    def surface(self):
        self.r["windows"] = {}
        for side in ("T","B"):
            cu, mask, paste = ["G"+side+k for k in ("L","S","P")]
            index = self.flashes[mask]
            openings = self.plots[mask].image
            cream = self.plots[paste].image
            if side == "B" and self.plots[paste].ops:
                self.risk("BOTTOM_PASTE",paste)
            records, gaps = {}, []
            for (ka,a),(kb,b) in combinations(index.items(),2):
                gap = a.gap(b)
                gaps.append({"pads":[ka,kb],"gap":gap})
                self.limit("MASK_DAM",[ka,kb],gap,.08)
            for key,f in self.flashes[cu].items():
                if key in self.vias:
                    if f.geo.intersection(openings).area > TINY:
                        self.risk("VIA_MASK",key,layer=mask)
                    continue
                actual = f.geo.intersection(self.metal[cu])
                area = f.geo.intersection(cream).area
                records[key] = {"paste_intersection":area, "exposed":actual.intersection(openings).area}
                if key not in index or actual.difference(index[key].geo).area > TINY:
                    self.risk("MASK_COVER",key,layer=mask)
                if self.expected[key]["paste"] is None or side=="B":
                    if area > TINY:
                        self.risk("RESIDUAL_PASTE",key,layer=paste,area=area)
                else:
                    aperture = self.flashes[paste].get(key)
                    if aperture is not None:
                        outside = aperture.geo.difference(actual).area
                        if outside > TINY:
                            self.risk("PASTE_OFF_PAD",key,area=outside)
                        records[key]["aperture_area"] = aperture.geo.area
            for key,h in self.drill.items():
                if h.geo.intersection(cream).area > TINY:
                    self.risk("DRILL_PASTE",key,layer=paste)
            out = cream.difference(openings).area
            if out > TINY:
                self.risk("PASTE_OUTSIDE_MASK",paste,area=out)
            self.r["windows"][side] = {"mask_dam":extrema(gaps),"paste_outside_mask":out,"coverage":records}
        # 裸测盘的接触面积用实铜与实开口的交集，单独保留五针可触区。
        self.contacts = {k:f.geo.intersection(self.metal["GTL"]).intersection(self.plots["GTS"].image)
                         for k,f in self.flashes["GTL"].items() if k.startswith("J2.")}
        self.r["J2"] = {k:{"exposed":p.area, "bounds":p.bounds, "net":self.expected[k]["net"],
                           "xy":self.flashes["GTL"][k].xywh[:2]} for k,p in self.contacts.items()}

    def silk(self):
        ink = self.plots["GTO"].image
        report = {}
        if self.plots["GBO"].ops:
            self.risk("BOTTOM_SILK","GBO")
        for l in ("GTS","GTP","GBS","GBP"):
            image = self.plots[l].image
            silk = self.plots["G"+l[1]+"O"].image
            area = image.intersection(silk).area
            avg = geometry_gap(image,silk) if not image.is_empty and not silk.is_empty else None
            report[l] = {"overprint":area,"distance":avg}
            if area > TINY:
                self.risk("SILK_OVERPRINT",l,area=area)
            if l.endswith("S") and avg:
                self.limit("SILK_TO_MASK",l,avg["gap"],.20)
        if ink.is_empty:
            self.risk("SILK_EMPTY","GTO")
            return
        report["edge"] = self.limit("SILK_EDGE","GTO",edge(ink),.50)
        zones, occupied = {}, {}
        for key,mark in self.ref["silk"].items():
            zones[key] = box(*mark["bounds"])
            occupied[key] = ink.intersection(zones[key])
            if occupied[key].is_empty or occupied[key].area <= TINY:
                self.risk("SILK_MISSING",key)
            if mark["shape"]=="DOT":
                xy = list(zones[key].centroid.coords[0])
                marks = match(self.plots["GTO"].flashes,xy)
                if len(marks)!=1 or marks[0].kind!="C" or max(map(abs,delta(marks[0].xywh,xy+[.5,.5])))>GRID+TINY:
                    self.risk("SILK_DOT",key,actual=[f.data() for f in marks])
                report.setdefault("dots",{})[key] = [f.data() for f in marks]
        outside = ink.difference(union_all(list(zones.values())).buffer(GRID))
        if outside.area > TINY:
            self.risk("SILK_EXTENT","GTO",area=outside.area,bounds=outside.bounds)
        report["outside"] = outside.area
        report["labels"] = {k:{"area":p.area,"bounds":p.bounds} for k,p in occupied.items() if not p.is_empty}
        pairs = []
        for (ka,a),(kb,b) in combinations(occupied.items(),2):
            if a.is_empty or b.is_empty:
                continue
            gap = a.distance(b)
            pairs.append({"gap":gap,"marks":[ka,kb]})
            self.limit("SILK_SPACE",[ka,kb],gap,.2)
        report["minimum"] = extrema(pairs)
        to_body = []
        for k,bounds in self.ref["bodies"].items():
            gap = ink.distance(box(*bounds))
            to_body.append({"body":k,"gap":gap})
            self.limit("SILK_TO_BODY",k,gap,.20)
        report["body"] = extrema(to_body)
        self.r["silk"] = report
