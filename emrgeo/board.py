"""Convert a reopened board and its plan to millimetres for offline CAM checks.

Supports rectilinear plans on the µm grid, top-side SMD pads (0°/180°),
straight segments, optional through vias and tiled reference planes.
Silkscreen here is text metadata. The process check measures the Gerber strokes.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from copy import deepcopy
import json
import math
import re

from . import lands


def _require(ok, where):
    if not ok:
        raise ValueError(f"Board geometry: {where}")


def _index(items, key, label):
    result = {}
    for row in items:
        k = row[key] if isinstance(key, str) else key(row)
        _require(k not in result, f"duplicate {label} {k}")
        result[k] = row
    return result


def _um(mil):
    # Native coordinates have a 0.0001 mil step. Reject off-grid data before
    # rounding to the integer micrometres used by this family of plans.
    _require(type(mil) in (int, float) and math.isfinite(mil), "invalid mil value")
    v = mil * 25.4
    _require(abs(v - round(v)) <= 0.001271, f"off-grid coordinate {mil} mil")
    return round(v)


def _point(p):
    x, y = p
    _require(type(x) is type(y) is int, "integer µm point required")
    return [x / 1000, y / 1000]


def _rect(bounds):
    a, b, c, d = bounds
    _require(a < c and b < d, f"degenerate rectangle {bounds}")
    return [[x / 1000, y / 1000] for x, y in ((a, b), (c, b), (c, d), (a, d))]


def _bounds(path):
    _require(len(path) == 11 and path[2] == "L" and path[:2] == path[-2:],
             "unsupported native path")
    xy = list(map(_um, path[:2] + path[3:]))
    pts = list(zip(xy[::2], xy[1::2]))
    _require(len(set(pts)) == 4 and all((x == u) != (y == v)
             for (x, y), (u, v) in zip(pts, pts[1:])), "non-rectangular native path")
    xs, ys = zip(*pts)
    return min(xs), min(ys), max(xs), max(ys)


def _copper_order(count):
    # The native bottom ID is 2, irrespective of layer count.
    _require(type(count) is int and 4 <= count <= 34 and not count % 2,
             "expected an even multilayer stack with up to 32 inner layers")
    return [1, *range(15, 13 + count), 2]


def _stack(rb, count):
    order = _copper_order(count)
    layers = _index(rb["layers"], "id", "layer")
    states = _index(rb["signalStates"], lambda x: x[0], "layer state")
    _require(layers.keys() == set(order) == {i for i, (_, active) in states.items() if active == 1}
             and all(l["type"] == "SIGNAL" and l["layerStatus"] == 1 for l in layers.values()),
             "active signal layers")
    stack = rb["stackup"]
    rows = stack["layers"]
    _require(stack["unit"] == "mil" and [r["zIndex"] for r in rows] ==
             sorted({r["zIndex"] for r in rows}), "stackup order or units")
    core = [r for r in rows if r["kind"] != "other"]
    _require([r["kind"] for r in core] == ["copper", "dielectric"] * (count-1) + ["copper"]
             and [r["layerId"] for r in core[::2]] == order, "copper/dielectric sequence")
    total = sum(r["thickness"] for r in rows)
    _require(abs(total - stack["totalThickness"]) < 1e-8, "stackup total")
    z, copper = 0, []
    for r in core:
        t = r["thickness"] * 0.0254
        _require(t > 0, "non-positive stack layer")
        if r["kind"] == "copper":
            _require(r["material"] == "Cu", "non-Cu signal layer")
            copper.append(z + t/2)
        z += t
    return order, [round(h - copper[0], 9) for h in copper]


_CIRCLE = tuple((math.cos(math.tau*i/256), math.sin(math.tau*i/256)) for i in range(256))


def _land(pin, part, source, api, sign):
    ref, (x, y, angle) = part["ref"], part["pose"]
    key = ref + "." + pin["id"]
    dx, dy = pin["at"]
    cx, cy = x + sign * dx, y + sign * dy
    w, h = pin["size"]
    form = pin.get("shape", "rect")
    _require(form in {"circle", "rect"} and (form == "rect" or w == h)
             and all(type(v) is int and v > 0 for v in (w, h)), f"{key} shape")
    _require(source["net"] == pin["net"] == api["net"] and
             source.get("shape", "rect") == form and
             source["rect"] == [cx-w/2, cy-h/2, cx+w/2, cy+h/2], f"{key} transformed pad")
    _require(api["layer"] == 1 and api["rotation"] == angle, f"{key} pad side/angle")
    shape = api["shape"]
    _require((form == "circle" and shape[0] == "ELLIPSE" and len(shape) == 3) or
             (form == "rect" and shape[0] == "RECT" and shape[3:] == [0]), f"{key} native shape")
    _require(len(api["center"]) == 2, f"{key} center")
    display = [*api["center"], *shape[1:3]]
    target = [cx, cy, w, h]
    _require([round(v/25.4, 1) for v in target] == display, f"{key} 0.1 mil display")
    expand = api["expansion"]
    mask, paste = expand["topSolderMask"], expand["topPasteMask"]
    # Expected paste follows assembly intent even if a bad export has a residual aperture.
    _require(mask == expand["bottomSolderMask"] and paste == expand["bottomPasteMask"]
             and all(type(v) in (int, float) and math.isfinite(v) for v in (mask, paste))
             and min(w,h) + 50.8 * mask > 0 and (not part["fit"] or paste == 0),
             f"{key} mask/paste expansion")
    poly = _rect(source["rect"])
    radius = 0.0
    if form == "circle":
        radius = w/2000
        poly = [[round(cx/1000 + radius*u, 12), round(cy/1000 + radius*v, 12)] for u, v in _CIRCLE]
    return dict(uid=key, pin=pin["id"], net=pin["net"], x=cx/1000, y=cy/1000,
                w=w/1000, h=h/1000, r=radius, angle=angle, shape=form, poly=poly,
                layers=[1], paste=part["fit"], pad_type="smd", drill=0, drill_w=0, drill_h=0,
                hole=[], mask_expansion_mm=mask * 0.0254, paste_expansion_mm=paste * 0.0254,
                layer_names=["F.Cu", "F.Paste", "F.Mask"] if part["fit"] else ["F.Cu", "F.Mask"])


def _components(plan, rb, profile, nets):
    explicit = plan.get("geometry") == "land-v1"
    parts = _index(plan["parts"], "ref", "component")
    poses = _index(rb["after"], "ref", "component readback")
    source = _index(plan["pads"], "id", "absolute pad")
    detail = _index(rb["detail"], lambda p: p["ref"] + "." + p["number"], "pad readback")
    declared = _index([(p, net) for net, row in nets.items() for p in row["pins"]],
                      lambda p: p[0], "terminal")
    if explicit:
        for c in parts.values():
            for pin in c["pins"]:
                if pin["net"] == "":
                    key = c["ref"] + "." + pin["id"]
                    _require(key not in declared, f"{key} isolated pad cannot have a net")
                    declared[key] = key, ""
    _require(parts and source and parts.keys() == poses.keys()
             and source.keys() == detail.keys() == declared.keys(),
             "component/pad/net inventory")
    contacts = profile.get("assembly", {}).get("non_bom_features", [])
    _require(isinstance(contacts, list) and len(set(contacts)) == len(contacts)
             and set(contacts) <= {r for r,c in parts.items() if c["fit"] is False},
             "non_bom_features must identify distinct unfitted PCB items")
    components, seen = [], set()
    for ref, c in parts.items():
        x, y, a = c["pose"]
        api = poses[ref]
        side, rx, ry, angle = api["position"]
        _require(side == 1 and type(a) is int and (explicit or a in (0, 180))
                 and [_um(rx),_um(ry),angle] == c["pose"]
                 and api["locked"] is c["locked"] and type(c["locked"]) is type(c["fit"]) is bool
                 and api["bom"] is c["fit"] and api["other"]["Footprint"] == c["footprint"]
                 and api.get("mpn", "") == c["mpn"] and api["other"]["Value"] == c["value"]
                 and api["other"]["EMR_Fitted"] == ("yes" if c["fit"] else "no"),
                 f"{ref} component placement, footprint or fit")
        sign = 1 if a == 0 else -1
        links = _index(api["padNets"], "padNumber", f"{ref} pad link")
        _require(Counter(api["pads"]) == Counter(p["id"] for p in c["pins"])
                 == Counter(links.keys()), f"{ref} pin/net inventory")
        pads = []
        for pin in c["pins"]:
            key = ref + "." + pin["id"]
            _require(key not in seen and declared[key][1] == pin["net"] == links[pin["id"]]["net"],
                     f"{key} pin/net")
            seen.add(key)
            pads.append(lands.land(pin, c, source[key], detail[key], plan["mask"]) if explicit else
                        _land(pin, c, source[key], detail[key], sign))
        x0,y0,x1,y1 = c["box"]
        corner, opposite = lands.absolute(c, (x0, y0)), lands.absolute(c, (x1, y1))
        xs, ys = (sorted(pair) for pair in zip(corner, opposite))
        state = "populated" if c["fit"] else ("non_bom_feature" if ref in contacts else "dnp")
        components.append(dict(ref=ref, value=c["value"], package=c["footprint"], part_number=c["mpn"],
                               x=x/1000, y=y/1000, angle=a, side="T", fixed=c["locked"], fit=c["fit"],
                               assembly=state, pads=pads, body_basis=c.get("body_basis", "plan placement box"),
                               body=_rect([xs[0],ys[0],xs[1],ys[1]]), net_tie_pad_groups=[]))
        if explicit:
            components[-1].update(template=c["template"], first=c["first"])
    _require(seen == source.keys(), "unbound absolute pads")
    return components


def _routes(plan, rb, order, nets):
    tracks, vias = [], []
    route, holes = Counter(), Counter()
    for t in plan["lines"]:
        name, layer, width = t["net"], t["layer"], t["width"]
        n = nets[name]
        _require(len(n["pins"]) > 1 and type(layer) is int and 1 <= layer <= len(order) and layer in n["layers"]
                 and (len(order) == 2 or width == n.get("width", plan["width"]))
                 and type(width) is int and width > 0 and t["a"] != t["b"],
                 f"{name} track layer, width or endpoint")
        route[name, order[layer-1], width, *sorted((tuple(t["a"]), tuple(t["b"])))] += 1
        tracks.append(dict(net=name, layer=layer, w=width/1000, a=_point(t["a"]), b=_point(t["b"])))
    for t in rb["lines"]:
        ends = [tuple(map(_um, t[k])) for k in ("start", "end")]
        route[t["net"], t["layer"], _um(t["width"]), *sorted(ends)] -= 1
    _require(not any(route.values()), "track count, net, layer, width or endpoints")
    if len(order) == 2 and plan.get("geometry") != "land-v1":
        _require(not plan["vias"] and not rb.get("vias") and rb["viaCount"] == 0,
                 "the planar format cannot describe holes")
        return tracks, vias
    _require(plan["via"] > plan["drill"] > 0, "via annulus")
    for v in plan["vias"]:
        _require(len(nets[v["net"]]["pins"]) > 1, "via on a single-pin net")
        holes[v["net"], *v["at"]] += 1
        x, y = _point(v["at"])
        vias.append(dict(net=v["net"], x=x, y=y, lo=1, hi=len(order),
                         d=plan["via"]/1000, drill=plan["drill"]/1000))
    for v in rb["vias"]:
        holes[v["net"], _um(v["x"]), _um(v["y"])] -= 1
        _require(v["viaType"] == 0 and not v["blind"] and
                 all(v[k] == 2 * round(plan[d] / 50.8, 1)
                     for k,d in (("diameter","via"), ("holeDiameter","drill"))),
                 f"{v['id']} via span or radius display")
    _require(rb["viaCount"] == len(vias) and not any(holes.values()), "via count, centre or net")
    return tracks, vias


def _planes(plan, rb, order):
    # FILL records in these projects are nonoverlapping positive rectangles.
    # Verify coverage against the union of square antipads on each reference.
    from shapely import box, union_all

    x0,y0,x1,y1 = plan["board"]
    m, r = plan["plane_inset"], plan["antipad"]
    outer = (x0+m, y0+m, x1-m, y1-m)
    _require(r > 0 and m >= 0, "invalid antipad or plane inset")
    ground, = {c["net"] for c in rb["copper"]}
    windows = [box(x-r,y-r,x+r,y+r) for via in plan["vias"] if via["net"] != ground
               for x,y in [via["at"]]]
    expected = box(*outer).difference(union_all(windows))
    zones, fills = [], []
    tiles = {2: [], len(order)-1: []}
    for layer in tiles:
        zones.append(dict(layer=layer, net=ground, poly=_rect(outer), holes=[], priority=1,
                          clearance=plan["gap"]/1000, connect_pads="solid", kind="static"))
    for row in rb["copper"]:
        layer = order.index(row["layer"]) + 1
        _require(layer in tiles and row["fillMode"] == 0, f"{row['id']} unexpected FILL")
        bounds = _bounds(row["points"])
        tiles[layer].append(box(*bounds))
        fills.append(dict(net=ground, layer=layer, poly=_rect(bounds), holes=[],
                          zone_index=list(tiles).index(layer), zone_id=f"static@{layer}",
                          clearance=plan["gap"]/1000, source_uid=row["id"]))
    for layer, pieces in tiles.items():
        _require(sum(p.area for p in pieces) == expected.area and union_all(pieces).equals(expected),
                 f"L{layer} plane coverage or antipad union")
    return zones, fills


def _object(items):
    result = dict(items)
    _require(len(result) == len(items), "duplicate JSON key")
    return result


def _json(value):
    return json.loads(value, object_pairs_hook=_object)


def _display_setting(ident, data):
    # These PRIMITIVE rows describe display preferences, not drawn objects.
    tag, category, slot = _json(ident)
    _require(tag == "PRIMITIVE" and category in {"DRC", "PROHIBITEDREGION", "PARTITION"}
             and type(slot) is int and slot == 0 and set(data) == {"display", "color"}
             and type(data["display"]) is bool and re.fullmatch(r"#[a-fA-F0-9]{6}", data["color"]),
             "unsupported PRIMITIVE payload")


def _pcb_records(payload, rb):
    """Read the active folder-format PCB and its local land library, by UUID."""
    from layers import read_native

    native = read_native(payload, rb["active"]["uuid"], revision=rb.get("variant", rb.get("revision")))
    pcb, footprints = defaultdict(dict), {}
    for uuid, doc in native.docs.items():
        if doc.data["docType"] == "FOOTPRINT":
            table = footprints[uuid] = defaultdict(dict)
        elif doc.data["docType"] == "PCB":
            table = pcb
        else:
            continue
        for ident, (header, data) in doc.objects.items():
            if data is None:
                continue
            tag = header["type"]
            if tag == "PRIMITIVE":
                _display_setting(ident, data)
            table[tag][ident] = data
    _require(pcb["META"]["META"]["board"] == rb["board"]["uuid"] and
             pcb["META"]["META"]["title"] == rb["active"]["name"], "PCB document metadata")
    for table in (pcb, *footprints.values()):
        canvas = table["CANVAS"]["CANVAS"]
        _require(canvas["unit"] == "mil" and canvas["originX"] == canvas["originY"] == 0,
                 "unsupported PCB canvas units or origin")
    return pcb, footprints


def _near(a, b):
    return (type(a) in (int, float) and type(b) in (int, float)
            and math.isclose(a, b, abs_tol=1e-8, rel_tol=0))


def _native_stack(pcb, rb):
    layers = {}
    for key, data in pcb["LAYER"].items():
        tag, layer = _json(key)
        _require(tag == "LAYER" and type(layer) is int and layer not in layers,
                 "invalid or duplicate native layer")
        layers[layer] = data
    signal = {k for k,v in layers.items() if v["use"] and v["layerType"] in ("TOP","BOTTOM","SIGNAL")}
    _require(layers[1]["layerType"] == "TOP" and layers[2]["layerType"] == "BOTTOM",
             "invalid outer copper layer order")
    if "stackup" not in rb:
        _require(signal == {1, 2} and not pcb["LAYER_PHYS"], "unsupported stack for planar design")
        return
    physical = _index(rb["stackup"]["layers"], "layerId", "physical stack")
    _require(Counter(tuple(_json(k)) for k in pcb["LAYER_PHYS"]) ==
             Counter(("LAYER_PHYS", i) for i in physical), "native layer inventory")
    _require(signal == {i for i,r in physical.items() if r["kind"] == "copper"}, "enabled copper")
    for key, native in pcb["LAYER_PHYS"].items():
        layer = _json(key)[1]
        row = physical[layer]
        _require(row["layerName"] == layers[layer]["layerName"] and
                 row["layerType"] == layers[layer]["layerType"] and
                 all(native[k] == row[k] for k in ("zIndex","material","permittivity","lossTangent")) and
                 _near(native["thickness"], row["thickness"]), f"native stack layer {layer}")


def _native_sites(pcb, library, rb, plan):
    explicit = plan.get("geometry") == "land-v1"
    locators = []
    parts = _index(plan["parts"], "ref", "designator")
    instances = _index(rb["after"], "id", "component ID")
    symbols = _index(rb["details"], "ref", "symbol")
    attrs = _index(pcb["ATTR"].values(), lambda a: (a["parentId"], a["key"]), "attribute")
    _require(instances.keys() == pcb["COMPONENT"].keys() and
             set(library) == {c["fp"] for c in instances.values()}, "native placement inventory")
    _require(Counter(tuple(_json(k)) for k in pcb["NET"]) ==
             Counter(("NET", n["net"]) for n in plan["nets"]), "native net inventory")
    links = {}
    for key, row in pcb["PAD_NET"].items():
        tag, ident, pin, pad_id = _json(key)
        site = ident, pad_id
        _require(tag == "PAD_NET" and site not in links, f"duplicate native pad link {site}")
        links[site] = pin, row["padNet"]
    detail = _index(rb["detail"], "id", "native land ID")
    disk_error = display_error = 0.0
    for ident, api in instances.items():
        ref, fp = api["ref"], api["fp"]
        c, disk = parts[ref], pcb["COMPONENT"][ident]
        x, y, a = c["pose"]
        expected = {"Designator": ref, "Footprint": fp, "Unique ID": symbols[ref]["unique"],
                    "Device": api["device"]["uuid"], "Name": api["name"],
                    "Value": c["value"],
                    "EMR_Fitted": "yes" if c["fit"] else "no", "EMR_Revision": rb["revision"],
                    "Add into BOM": "yes" if c["fit"] else "no", "Convert to PCB": "yes"}
        if c["mpn"] or (ident, "Manufacturer Part") in attrs:
            expected["Manufacturer Part"] = c["mpn"]
        if "EMR_BallOne" in api["other"]:
            expected["EMR_BallOne"] = api["other"]["EMR_BallOne"]
        _require(disk["attrs"]["Unique ID"] == expected["Unique ID"]
                 and _json(disk["attrs"]["DeviceName"]) == api["device"]
                 and all(attrs[ident, k]["value"] == v for k,v in expected.items())
                 and library[fp]["META"]["META"]["title"] == c["footprint"], f"{ref} native attributes")
        _require(disk["layerId"] == 1 and disk["angle"] == a and disk["locked"] is c["locked"]
                 and _near(disk["x"], api["position"][1]) and _near(disk["y"], api["position"][2]),
                 f"{ref} native placement")
        pins = _index(c["pins"], "id", f"{ref} local pin")
        locator_ids = {p["id"] for p in c["locators"]} if explicit else set()
        if explicit:
            locators.extend(lands.locators(c, api, library[fp]["PAD"], plan["mask"]))
        _require(Counter(p["num"] for p in library[fp]["PAD"].values()) ==
                 Counter(pins.keys() | locator_ids),
                 f"{ref} local pad inventory")
        for pid, land in library[fp]["PAD"].items():
            num = land["num"]
            if num in locator_ids:
                continue
            pin = pins[num]
            view = detail[ident+pid]
            label = ref + "." + num
            _require(links.pop((ident,pid), None) == (num,pin["net"]) and
                     (view["ref"],view["number"]) == (ref,num), f"{label} native terminal")
            if explicit:
                lands.native_pad(pin, land, label)
            else:
                _require(land["layerId"] == 1 and land["hole"] is None and not land["specialPad"]
                         and not land["netName"] and land["padType"] == "NORMAL"
                         and all(land[k] == 0 for k in ("padAngle","padOffsetX","padOffsetY","relativeAngle")),
                         f"{label} unsupported pad stack")
            shape = land["defaultPad"]
            _require(shape["padType"] == view["shape"][0] and shape.get("radius",0) == 0,
                     f"{label} native pad shape")
            actual = (land["centerX"], land["centerY"], shape["width"], shape["height"])
            _require(all(abs(25.4*v - nominal) < 0.00000128
                         for v, nominal in zip(actual, pin["at"] + pin["size"])),
                     f"{label} native local pad coordinates or size")
            for side in ("top", "bottom"):
                for mask in ("Solder", "Paste"):
                    field = side + mask
                    _require(land[field+"Expansion"] == view["expansion"][field+"Mask"],
                             f"{label} native {field} expansion")
            target = [*lands.absolute(c, pin["at"]), *pin["size"]]
            disk_pose = dict(pose=[disk["x"], disk["y"], a])
            physical = [*lands.absolute(disk_pose, actual[:2]), *actual[2:]]
            shown = [*view["center"], *view["shape"][1:3]]
            disk_error = max(disk_error, *(abs(m*25.4-t) for m,t in zip(physical,target)))
            display_error = max(display_error, *(abs(m*25.4-t) for m,t in zip(shown,target)))
    _require(not links, "unbound native pad links")
    result = dict(native_pads=len(detail), disk_pad_max_error_mm=round(disk_error/1000,12),
                  api_pad_max_error_mm=round(display_error/1000,12))
    if explicit:
        result.update(geometry="land-v1", locators=locators, native_npth=len(locators),
                      evidence_scope="Offline pad and hole contract. CLI export compatibility unverified.")
    return result


def _native_marks(pcb, rb):
    marks = _index(rb["silk"] + rb.get("orientation", []), "id", "silk ID")
    components = _index(rb["after"], "id", "placed ID")
    expected = [(c["ref"],c["ref"]) for c in components.values()]
    expected += [(c["ref"],c["other"]["EMR_BallOne"]) for c in components.values()
                 if "EMR_BallOne" in c["other"]]
    _require(Counter(expected) == Counter((m["ref"],m["text"]) for m in marks.values()) and
             marks.keys() == {k for k,a in pcb["ATTR"].items() if a["valueVisible"] or a["keyVisible"]},
             "silk and orientation inventory")
    for key,item in marks.items():
        a = pcb["ATTR"][key]
        _require(components[a["parentId"]]["ref"] == item["ref"] and
                 a["value"] == item["text"] and a["valueVisible"] is item["visible"] is True and
                 not a["keyVisible"] and not a["mirror"] and not a["reverse"] and
                 a["locked"] is item.get("locked", False) and a["origin"] == "CENTER_MIDDLE"
                 and item["align"] == 5 and
                 a["angle"] == item["rotation"] and a["layerId"] == item["layer"] == 3 and
                 all(_near(a[k], item[v]) for k,v in (("x","x"),("y","y"),("fontSize","height"),
                                                       ("strokeWidth","width"))),
                 f"{item['ref']} native silk metadata")
    notes = _index(rb.get("notes", []), "id", "silk note")
    _require(pcb["STRING"].keys() == notes.keys(), "native note inventory")
    for key, item in notes.items():
        a = pcb["STRING"][key]
        _require(a["text"] == item["text"] and not a["mirror"] and not a["reverse"]
                 and a["angle"] == item["angle"] and a["layerId"] == item["layer"] == 3
                 and a["locked"] is item["locked"] and a["origin"] == "CENTER_MIDDLE" and item["align"] == 5
                 and all(_near(a[k], item[v]) for k,v in (("x","x"),("y","y"),("fontSize","height"),
                                                           ("strokeWidth","width"))), "native silk note")
    return len(marks) + len(notes)


def _native_copper(pcb, rb, plan):
    errors = defaultdict(float)
    for kind, bucket in (("POLY","outline"), ("LINE","lines"), ("FILL","copper"), ("VIA","vias")):
        items = _index(rb.get(bucket, []), "id", bucket)
        _require(items.keys() == pcb[kind].keys(), f"native {kind} inventory")
        for key, api in items.items():
            row = pcb[kind][key]
            where = f"native {kind} {key}"
            _require((api["net"] or "") == row["netName"] and api["locked"] is row["locked"],
                     f"{where} net/lock")
            if kind == "VIA":
                _require(row["viaType"] == "NORMAL" and not row["unusedInnerLayers"]
                         and _near(row["centerX"], api["x"]) and _near(row["centerY"], api["y"])
                         and row["topSolderExpansion"] is row["bottomSolderExpansion"] is None,
                         f"{where} centre, span or tenting")
                for field, shown, nominal in (("viaDiameter","diameter","via"),
                                              ("holeDiameter","holeDiameter","drill")):
                    _require(_um(row[field]) == plan[nominal], f"{where} {field}")
                    for src, val in (("disk",row[field]), ("api",api[shown])):
                        name = f"{src}_{nominal}_diameter_max_error_mm"
                        errors[name] = max(errors[name], round(abs(val*25.4-plan[nominal])/1000,12))
                continue
            _require(row["layerId"] == api["layer"] and _near(row["width"], api["width"]),
                     f"{where} layer/width")
            if kind == "LINE":
                _require(all(_near(row[k],v) for k,v in zip(("startX","startY","endX","endY"),
                                                             api["start"]+api["end"])), f"{where} ends")
            else:
                if kind == "FILL":
                    _require(row["fillStyle"] == "SOLID" and not row["isBridgingCopper"],
                             f"{where} unsupported fill")
                    path, = row["path"]
                else:
                    path = row["path"]
                _require(_bounds(path) == _bounds(api["points"]), f"{where} contour")
    return dict(errors, native_tracks=len(pcb["LINE"]), native_vias=len(pcb["VIA"]),
                native_fill_rectangles=len(pcb["FILL"]))


def _grid_mm(value):
    _require(type(value) in (int, float) and math.isfinite(value), "invalid mm value")
    v = value * 1000
    _require(abs(v - round(v)) < 1e-8, "plan must be on the µm grid")
    return round(v)


def _planar(plan, rb, library):
    """Expand the mm site/trace format using the actual local footprint library."""
    _require(not plan["vias"] and not rb.get("copper") and not rb.get("stackup")
             and not rb.get("orientation") and not rb.get("marks"), "unsupported planar features")
    _require(set(plan) == {"sites", "tracks", "vias", "outline", "silks"}, "planar plan fields")
    path = [tuple(map(_grid_mm, p)) for p in plan["outline"]]
    _require(len(path) == 5 and path[0] == path[-1] and len(set(path)) == 4
             and all((x == u) != (y == v) for (x,y),(u,v) in zip(path, path[1:])),
             "planar outline must be a closed rectangle")
    xs, ys = zip(*path)
    sites = plan["sites"]
    names = _index(rb["after"], "ref", "site")
    _require(sites.keys() == names.keys(), "plan/readback site inventory")
    labels = {m["ref"]: (_um(m["x"]), _um(m["y"])) for m in rb["silk"]}
    _require(labels.keys() == sites.keys()
             and all(tuple(map(_grid_mm, plan["silks"][ref])) == pos for ref, pos in labels.items()),
             "designator positions")
    notes = Counter((_um(m["x"]), _um(m["y"])) for m in rb["notes"])
    _require(notes == Counter(tuple(map(_grid_mm, p)) for k,p in plan["silks"].items()
                              if k not in sites), "silk note positions")
    view = _index(rb["detail"], lambda row: (row["ref"], row["number"]), "land")
    parts, pads, nets, lines = [], [], {}, []
    for ref, (sx, sy, a) in sites.items():
        x, y = _grid_mm(sx), _grid_mm(sy)
        c = names[ref]
        sign = 1 if a == 0 else -1
        pins, bounds = [], []
        for link in c["padNets"]:
            num, net = link["padNumber"], link["net"]
            _require(isinstance(num, str) and num and isinstance(net, str) and net,
                     f"{ref} pin or net missing")
            item = view[ref, num]
            if library is None:
                # Display values have only 0.1 mil precision. This path is for previews.
                cx, cy, w, h = (round(v * 25.4) for v in item["center"] + item["shape"][1:3])
                dx, dy = sign * (cx - x), sign * (cy - y)
                shape = item["shape"][0]
            else:
                pid = item["id"].removeprefix(c["id"])
                local = library[c["fp"]]["PAD"][pid]
                shape = local["defaultPad"]["padType"]
                dx, dy = _um(local["centerX"]), _um(local["centerY"])
                w, h = (_um(local["defaultPad"][k]) for k in ("width", "height"))
                cx, cy = x + sign*dx, y + sign*dy
            key = f"{ref}.{num}"
            form = {"RECT": "rect", "ELLIPSE": "circle"}[shape]
            pins.append(dict(id=num, net=net, at=[dx,dy], size=[w,h], shape=form))
            pads.append(dict(id=key, net=net, rect=[cx-w/2, cy-h/2, cx+w/2, cy+h/2], shape=form))
            bounds.append((dx-w/2, dy-h/2, dx+w/2, dy+h/2))
            nets.setdefault(net, dict(net=net, pins=[], layers=[1]))["pins"].append(key)
        box = [op(z) for op,z in zip((min,min,max,max), zip(*bounds))]
        parts.append(dict(ref=ref, pose=[x,y,a], value=c["other"]["Value"],
                          footprint=c["other"]["Footprint"], mpn=c.get("mpn",""),
                          fit=c["bom"], locked=c["locked"], pins=pins, box=box,
                          body_basis="land envelope only"))
    for row in _index(plan["tracks"], "id", "route").values():
        points = [list(map(_grid_mm, p)) for p in row["points"]]
        _require(len(points) >= 2 and type(row["layer"]) is int and row["layer"] == 1,
                 "planar tracks require at least two top-side points")
        for a,b in zip(points, points[1:]):
            lines.append(dict(net=row["net"], layer=row["layer"], width=_grid_mm(row["width"]),
                              a=a, b=b))
    return dict(id=rb["boardName"], parts=parts, pads=pads, nets=list(nets.values()),
                lines=lines, vias=[], keepouts=[], layers=2, board=[min(xs),min(ys),max(xs),max(ys)],
                pairs=[], loops=[], domains=[], protections=[])


def _signals(plan, rb):
    order = _copper_order(plan["layers"])
    ground, = {row["net"] for row in rb["copper"]}
    layers = sorted({order.index(row["layer"]) + 1 for row in rb["copper"]})
    _require(type(plan["stitch"]) is int and plan["stitch"] > 0, "reference via search radius")
    return dict(ground_net=ground, ground_layers=layers, via_radius_mm=plan["stitch"] / 1000)


def defaults(plan, readback, non_bom_features=()):
    """Initial manifest fields. Bare contacts must be explicitly distinguished from DNP."""
    profile = dict(assembly=dict(non_bom_features=list(non_bom_features)))
    if readback.get("variant", readback.get("revision")) in ("WP", "WPT", "WM", "WD", "WU"):
        profile.update(rules=dict(clearance=.15, edge=.50))
    elif "parts" in plan and plan.get("geometry") != "land-v1":
        profile["signals"] = _signals(plan, readback)
    spec = dict(schema="inspect-v1", board=readback["boardName"], units="mm", native="native",
                revision=readback.get("variant", readback["revision"]), profile=profile, options={})
    return spec, profile


def _intent(plan, board, profile, rb):
    pads = {p["uid"]: p["net"] for c in board["components"] for p in c["pads"]}
    if board["fills"]:
        signals = _signals(plan, rb)
        ground = signals["ground_net"]
        _require(profile.get("signals") == signals and ground in board["nets"], "reference plane intent")
    else:
        _require(not profile.get("signals") and not plan["pairs"] and not plan["loops"],
                 "planar format has no declared signal paths")
    for pair in plan["pairs"]:
        nets = [pair["p"], pair["n"]]
        _require(nets[0] != nets[1] and all([pads[uid] for uid in pair[k]] == nets
                 for k in ("src", "dst")) and all(pair["src"][i] != pair["dst"][i] for i in (0, 1)),
                 "differential terminal or polarity mismatch")
        _require(all(type(pair[k]) is int and pair[k] >= 0 for k in ("spacing", "skew", "max_uncoupled"))
                 and pair["spacing"] > 0, "differential plan limits")
    for loop in plan["loops"]:
        a, b = loop["power"]
        _require(pads[a] == pads[b] != ground and [pads[uid] for uid in loop["ground"]]
                 == [ground, ground], "power/return endpoints")
    for domain in plan["domains"]:
        _require({pads[uid] for uid in [domain["source"], *domain["loads"]]} == {domain["net"]},
                 "power domain endpoints")
    for key in ("pairs", "loops", "domains", "protections"):
        board[key] = deepcopy(plan[key])
    board["intent_units"] = "um"


def _adapt(plan, rb, spec, profile, pcb_bytes):
    _require(spec["board"] == rb["boardName"] and spec["revision"] == rb.get("variant", rb["revision"])
             and spec.get("units", "mm") == "mm" and spec.get("profile", profile) == profile,
             "manifest and readback identity")
    if spec["revision"] in ("WP", "WPT", "WM", "WD", "WU"):
        from .wp_geometry import build
        _require(pcb_bytes is not None, "work-light geometry requires a native PCB")
        return build(plan, rb, spec, profile, *_pcb_records(pcb_bytes, rb))
    if spec["revision"] in ("AP", "AM", "AD", "AU"):
        from .trigger import build
        return build(plan, rb, spec, profile, *_pcb_records(pcb_bytes, rb))
    _require(not rb.get("marks"), "unsupported marker primitives")
    pcb, library = _pcb_records(pcb_bytes, rb) if pcb_bytes is not None else (None, None)
    explicit = "geometry" in plan
    if explicit:
        _require(plan["geometry"] == "land-v1" and pcb is not None and plan["id"] == spec["board"],
                 "unsupported geometry version, missing native board or identity mismatch")
        lands.validate(plan, rb, profile)
        order, z, layer_names = [1, 2], None, ["TOP", "BOTTOM"]
        zones, fills = [], []
        rules = {k: plan[k]/1000 for k in ("width", "drill", "via", "edge", "annular",
                                          "hole_gap", "npth_gap")}
        rules["clearance"] = plan["gap"]/1000
    elif "sites" in plan:
        plan = _planar(plan, rb, library)
        order, z = [1, 2], None  # No physical thickness evidence in this input format.
        layer_names = ["TOP", "BOTTOM"]
        rules = dict(profile.get("rules", {}))
        _require(set(rules) <= {"clearance", "edge"}
                 and all(type(v) in (int,float) and math.isfinite(v) and v > 0 for v in rules.values()),
                 "invalid planar clearance or edge rule")
        zones, fills = [], []
    else:
        _require(plan["id"] == spec["board"] and "rules" not in profile,
                 "multilayer identity or conflicting plan rules")
        order, z = _stack(rb, plan["layers"])
        layer_names = [r["layerName"] for r in rb["stackup"]["layers"] if r["kind"] == "copper"]
        zones, fills = _planes(plan, rb, order)
        _require(all(type(plan[k]) is int and plan[k] > 0 for k in ("width", "drill", "via", "edge", "gap")),
                 "invalid plan rules")
        rules = {k: plan[k]/1000 for k in ("width", "drill", "via", "edge")}
        rules.update(clearance=plan["gap"]/1000, exceptions=[
            dict(net=n["net"], width=n["width"]/1000, clearance=plan["gap"]/1000)
            for n in plan["nets"] if n.get("width", plan["width"]) != plan["width"]])
    outline, = rb["outline"]
    _require(outline["layer"] == 11 and list(_bounds(outline["points"])) == plan["board"], "board outline")
    nets = _index(plan["nets"], "net", "net")
    components = _components(plan, rb, profile, nets)
    tracks, vias = _routes(plan, rb, order, nets)
    keepouts = [dict(layers=list(k["layers"]), poly=_rect(k["rect"]), tracks=True, vias=True,
                     pads=False, copper=False, parts=False) for k in plan["keepouts"]]
    silk = [{**m, **{k:round(m[k]*.0254, 10) for k in ("x", "y", "width", "height")}}
            for m in rb["silk"] + rb.get("orientation", []) + rb.get("notes", [])]
    check = {"native_verified": False, "basis": "preview with rounded API values"}
    if pcb is not None:
        _native_stack(pcb, rb)
        check = dict(native_verified=True, basis="PCB and local footprints checked against readback",
                     native_marks=_native_marks(pcb, rb), **_native_sites(pcb, library, rb, plan),
                     **_native_copper(pcb, rb, plan))
        if z is not None:
            check["stack_thickness_mm"] = round(rb["stackup"]["totalThickness"]*.0254, 9)
    board = dict(id=plan["id"], units="mm", layers=len(order), layer_z_mm=z, layer_names=layer_names,
                 outline=_rect(plan["board"]), cutouts=[], nets=list(nets), rules=rules, keepouts=keepouts,
                 components=components, zones=zones, fills=fills, tracks=tracks, vias=vias, silk=silk,
                 package_features=[], extra_copper=[], geometry_check=check)
    if explicit:
        board["nets"].extend(p["net"] for c in components for p in c["pads"]
                             if not p["electrical_net"])
        board["locators"] = check["locators"]
        check.update(lands.nominal(board))
    _intent(plan, board, profile, rb)
    # The mixed-assembly input has no plane layers. Static planes in the
    # legacy multilayer format are internal and the pads are top-only.
    board["planes_report"] = dict(source="pad-layer-intersection", geometry=dict(zones=zones, thermals=[]),
                                  basis="No component pad shares a plane layer.")
    return board


def adapt(plan, readback, spec, profile, *, pcb_bytes=None):
    """Build the board model. Pass the native PCB bytes for all acceptance work."""
    try:
        return _adapt(plan, readback, spec, profile, pcb_bytes)
    except (TypeError, KeyError, IndexError, AttributeError, ValueError, OverflowError) as exc:
        raise ValueError(f"Unsupported or inconsistent board geometry ({exc})") from exc
