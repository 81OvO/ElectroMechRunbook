"""Project directed axes onto named copper islands after actual drills are subtracted."""
from collections import defaultdict
from math import dist, fsum

from shapely import LineString, Point, Polygon, prepare, union_all

from .routes import EPS, number, point


def _gaps(line, copper):
    """Open intervals lacking interior copper. Boundary coincidence is not coverage."""
    if copper.contains_properly(line):
        return []
    missing = line.difference(copper).union(line.intersection(copper.boundary))
    gaps = []
    for piece in getattr(missing, "geoms", [missing]):
        if piece.geom_type == "LineString" and piece.length > EPS:
            a, b = (line.project(Point(piece.coords[i])) for i in (0, -1))
            gaps.append((min(a, b), max(a, b)))
    return sorted(gaps)


class Copper:
    def __init__(self, ctx, profile):
        board, cam = ctx["board"], ctx["cam"]
        self.board = board
        if (cam.get("post_drill") is not True or cam.get("additional_model_copper")
                or cam.get("plates_inferred_from_board") or cam.get("mode", "raw") != "raw"
                or cam["units"] != "mm" or board["units"] != "mm" or cam["layers"] != board["layers"]
                or type(board["layers"]) is not int or board["layers"] < 2
                or (ctx.get("archive_sha256") and ctx["archive_sha256"] != cam.get("archive_sha256"))
                or (cam.get("id") and board.get("id") and cam["id"] != board["id"])):
            raise ValueError("Signals require matching post-drill CAM in millimetres")
        self.ground = profile["ground_net"]
        self.layers = profile["ground_layers"]
        self.radius = number(profile["via_radius_mm"], "via_radius_mm", positive=True)
        if (not isinstance(self.ground, str) or not self.ground
                or not isinstance(self.layers, list) or not self.layers
                or any(type(k) is not int or not 1 <= k <= board["layers"] for k in self.layers)
                or len(set(self.layers)) != len(self.layers)):
            raise ValueError("Invalid reference net or layers")
        self.fills = defaultdict(list)
        self.copper = {}
        for f in cam["fills"]:
            if type(f["layer"]) is not int or not 1 <= f["layer"] <= board["layers"]:
                raise ValueError("Invalid post-drill copper layer")
            self.fills[f["net"], f["layer"]].append(f)
        holes = {}
        for d in cam["drills"]:
            label = d.get("expected")
            if label:
                if label in holes:
                    raise ValueError(f"Duplicate plated drill {label}")
                holes[label] = d
        self.holes = {}
        self.contacts = {}
        for i, via in enumerate(board["vias"]):
            d = holes.get(f"v{i}")
            if (not d or d["plated"] is not True or d["net"] != via["net"]
                    or not 1 <= via["lo"] < via["hi"] <= board["layers"]
                    or not 0 < d["d"] < via["d"]
                    or not 0 < via["drill"] < via["d"] or abs(d["d"] - via["drill"]) > 1e-6
                    or (d["lo"], d["hi"]) != (via["lo"], via["hi"])
                    or any(dist(d[k], point(via)) > 8e-6 for k in ("a", "b"))):
                raise ValueError(f"Expected a matching plated round drill for via {i}")
            self.holes[i] = d
            if via["net"] == self.ground:
                self.contacts[i] = {k: self.contact(i, k, plane=True) for k in self.layers}

    def sheet(self, net, layer):
        key = net, layer
        if key not in self.copper:
            shapes = [Polygon(row["poly"], row["holes"]) for row in self.fills[key]]
            if any(p.is_empty or not p.is_valid for p in shapes):
                raise ValueError(f"Invalid CAM polygon on {net}, layer {layer}")
            copper = union_all(shapes) if shapes else Polygon()
            prepare(copper)
            self.copper[key] = copper
        return self.copper[key]

    def reference(self, layer):
        adjacent = [k for k in self.layers if abs(k - layer) == 1]
        return adjacent[0] if len(adjacent) == 1 else None

    def contact(self, index, layer, *, plane=False):
        """Test the annulus and, for ground, copper extending beyond the via land."""
        d = self.holes[index]
        if not d["lo"] <= layer <= d["hi"] or ("layers" in d and layer not in d["layers"]):
            return False
        via = self.board["vias"][index]
        center = Point(d["a"])
        ring = center.buffer((via["d"]+d["d"])/4, quad_segs=64).exterior
        plane_edge = center.buffer(via["d"]/2 + .010, quad_segs=64).exterior
        sheet = self.sheet(via["net"], layer)
        if sheet.covers(center):
            return False
        for piece in getattr(sheet, "geoms", [sheet]):
            if piece.contains_properly(ring) and (not plane or piece.contains_properly(plane_edge)
                    or piece.intersection(plane_edge).difference(piece.boundary).length > EPS):
                return True
        return False

    def nearby(self, findings):
        """Local via screen covering all non-ground vias, including power vias."""
        vias = self.board["vias"]
        candidates = [i for i, hits in self.contacts.items() if all(hits.values())]
        rows = []
        for i, v in enumerate(vias):
            if v["net"] == self.ground:
                continue
            distance, near = min(((dist(point(v), point(vias[j])), j) for j in candidates),
                                 default=(None, None))
            rows.append(dict(via=i, net=v["net"], xy=point(v), nearest_via=near,
                             distance_mm=distance, within=near is not None and distance <= self.radius + EPS))
        missed = [r["via"] for r in rows if not r["within"]]
        worst = max((r["distance_mm"] for r in rows if r["distance_mm"] is not None), default=None)
        if missed:
            findings.append(dict(code="GROUND_VIA_DISTANCE", severity="warn", vias=missed,
                radius_mm=self.radius, worst_mm=worst, candidates=len(candidates),
                message=f"{len(missed)}/{len(rows)} 处非地孔在 {self.radius:g} mm 内未证同一地孔接入全部指定参考层。"))
        return (dict(non_ground_vias=len(rows), ground_vias=len(self.contacts), via_radius_mm=self.radius,
                     ground_candidates_all=len(candidates), ground_beyond_all=len(missed), ground_worst_mm=worst),
                dict(layers=self.layers, net=self.ground, candidates=candidates, nearest=rows,
                     probe_outside_land_mm=.010))

    def project(self, arm, findings):
        """Check signal copper separately from the adjacent ground projection."""
        net = arm["net"]
        allowed = {}
        issues, missing = [], []
        for hop in arm["changes"]:
            i = hop["via"]
            d = self.holes[i]
            for layer in (hop["from_layer"], hop["to_layer"]):
                if not self.contact(i, layer):
                    issues.append(dict(via=i, layer=layer, reason="annulus"))
                # Exempt only the part of the centreline inside this active bore.
                allowed[layer, point(self.board["vias"][i])] = d["d"]/2 + dist(d["a"], point(self.board["vias"][i]))
        along = 0.
        for s in arm["segments"]:
            layer = s["layer"]
            line = LineString([s["a"], s["b"]])
            lo = allowed.get((layer, s["a"]), 0.)
            hi = line.length - allowed.get((layer, s["b"]), 0.)
            for a, b in _gaps(line, self.sheet(net, layer)):
                if min(b, hi) - max(a, lo) > EPS:
                    issues.append(dict(track=s["track"], layer=layer, interval_mm=[max(a, lo), min(b, hi)]))
            ref = self.reference(layer)
            if ref is None:
                raise ValueError(f"Expected one adjacent reference layer for {net} on layer {layer}")
            gaps = _gaps(line, self.sheet(self.ground, ref))
            s.update(reference_layer=ref, gaps_mm=gaps)
            for a, b in gaps:
                if missing and abs(missing[-1][1] - along - a) <= EPS and missing[-1][2] == layer:
                    missing[-1][1] = along+b
                else:
                    missing.append([along+a, along+b, layer])
            along += line.length
        total = fsum(b-a for a, b, _ in missing)
        longest = max((b-a for a, b, _ in missing), default=0.)
        arm.update(copper_supported=not issues, axis_off_gnd_mm=total, longest_gap_mm=longest)
        if issues:
            findings.append(dict(code="SIGNAL_AXIS_UNSUPPORTED", severity="fail", net=net, issues=issues,
                message=f"{net} 有 {len(issues)} 处信号轴线或过孔环缺少同网实铜，长度仅作设计对照。"))
        if total > EPS:
            findings.append(dict(code="GROUND_PROJECTION_GAP", severity="warn", net=net, axis_off_gnd_mm=total,
                longest_gap_mm=longest, message=f"{net} 缺参考地轴长 {total:.6f} mm，最长连续缺口 {longest:.6f} mm。"))
