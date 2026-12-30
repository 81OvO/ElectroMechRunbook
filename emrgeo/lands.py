"""Explicit land-v1 input for top SMD, mixed slotted connectors and bare probes.

Local dimensions and positions are integer micrometres. Disk data, rounded API
readback, independent plan and downstream manufacturing data stay distinct.
Hole records are an offline contract until confirmed on a real CLI sample.
"""
from __future__ import annotations

import math


def _require(ok, label):
    if not ok:
        raise ValueError(f"land-v1: {label}")


def _number(n):
    return type(n) in (int, float) and math.isfinite(n)


def _pair(row, label, *, size=False):
    _require(isinstance(row, list) and len(row) == 2 and
             all(type(i) is int and (not size or i > 0) for i in row), label)
    return row


def absolute(part, point):
    """Rotate in the native, positive-Y-up coordinate system."""
    x, y, a = part["pose"]
    dx, dy = point
    u, v = {0: (dx, dy), 90: (-dy, dx), 180: (-dx, -dy), 270: (dy, -dx)}[a]
    return x + u, y + v


def _gate(land, label):
    supported = {"groupId", "layerId", "locked", "zIndex", "netName", "num",
                 "centerX", "centerY", "padAngle", "hole", "defaultPad", "specialPad",
                 "padOffsetX", "padOffsetY", "relativeAngle", "plated", "padType",
                 "topSolderExpansion", "bottomSolderExpansion", "topPasteExpansion",
                 "bottomPasteExpansion", "connectMode", "spokeSpace", "spokeWidth",
                 "spokeAngle", "padLen"}
    _require(land.keys() <= supported and land["padType"] == "NORMAL" and land["specialPad"] == []
             and land["netName"] == "" and all(_number(land[k]) and land[k] == 0
                 for k in ("padAngle", "padOffsetX", "padOffsetY", "relativeAngle"))
             and all(land.get(k) is None for k in ("connectMode", "spokeSpace", "spokeWidth",
                                                   "spokeAngle"))
             and land.get("padLen", 0) == 0, f"{label} unsupported pad stack")


def _native_hole(data, form, size, label):
    _require(isinstance(data, dict) and set(data) == {"holeType", "width", "height"}
             and data["holeType"] == form
             and all(_number(data[k]) and abs(data[k]*25.4-v) < .00000128
                     for k, v in zip(("width", "height"), size)),
             f"{label} unsupported or mismatched native hole")


def native_pad(pin, land, label):
    _gate(land, label)
    slot = pin["process"] == "HAND"
    _require(land["layerId"] == (12 if slot else 1) and land["plated"] is True,
             f"{label} plating or layer")
    if slot:
        _native_hole(land["hole"], "SLOT", pin["slot"], label)
    else:
        _require(land["hole"] is None, f"{label} unexpected drill")
    shape = land["defaultPad"]
    _require(set(shape) == ({"padType", "width", "height", "radius"} if pin["shape"] == "rect"
                            else {"padType", "width", "height"}) and
             all(_number(x) for x in (shape["width"], shape["height"],
                                      land["centerX"], land["centerY"])), f"{label} native shape")


def _display(values):
    return [round(n/25.4, 1) for n in values]


def locators(part, component, records, mask):
    """Bind NPTH to the same footprint, with no PAD_NET or electrical pin."""
    ref = part["ref"]
    expected = {p["id"]: p for p in part["locators"]}
    actual = {p["number"]: p for p in component["locators"]}
    _require(len(actual) == len(component["locators"]) == len(expected)
             and actual.keys() == expected.keys(), f"{ref} locator readback inventory")
    holes = []
    for pid, record in records.items():
        num = record["num"]
        if num not in expected:
            continue
        point = expected[num]
        label = f"{ref}.{num}"
        view = actual[num]
        _gate(record, label)
        d = point["diameter"]
        _native_hole(record["hole"], "ROUND", [d, d], label)
        x, y = absolute(part, point["at"])
        opening = record["topSolderExpansion"]
        _require(record["layerId"] == 12 and record["plated"] is False and record["defaultPad"] is None
                 and _number(opening) and abs(25.4*opening-mask) < .00000128
                 and record["bottomSolderExpansion"] == opening
                 and record["topPasteExpansion"] is record["bottomPasteExpansion"] is None
                 and all(_number(record[k]) and abs(record[k]*25.4-v) < .00000128
                         for k, v in zip(("centerX", "centerY"), point["at"])),
                 f"{label} locator must be bare NPTH at local coordinates")
        _require(view == dict(id=component["id"]+pid, number=num, layer=12, plated=False,
                              center=_display([x, y]), hole=["ROUND", *_display([d, d])],
                              expansion=dict(topSolderMask=opening, bottomSolderMask=opening,
                                             topPasteMask=None, bottomPasteMask=None))
                 and view["plated"] is False, f"{label} locator API mismatch")
        holes.append(dict(uid=label, x=x/1000, y=y/1000, angle=part["pose"][2],
                          drill=d/1000, drill_w=d/1000, drill_h=d/1000,
                          net="", layers=[], plated=False, pad_type="npth", mask_expansion_mm=mask/1000))
    _require(len(holes) == len(expected), f"{ref} incomplete native locator inventory")
    return holes


def validate(plan, rb, profile):
    _require(plan["layers"] == 2 and type(plan["layers"]) is int and not rb.get("stackup")
             and not rb.get("copper") and not plan["pairs"] and not plan["loops"]
             and "signals" not in profile and "rules" not in profile,
             "requires an explicit two-layer plan, no filled planes or differential pairs")
    _require(set(plan) == {"id", "geometry", "layers", "parts", "pads", "nets", "board", "lines",
                           "vias", "keepouts", "width", "via", "drill", "edge", "gap", "annular",
                           "hole_gap", "npth_gap", "mask", "pairs", "loops", "domains", "protections"}
             and all(type(n) is int for n in plan["board"]), "unsupported plan fields")
    _require(all(type(plan[k]) is int and plan[k] > 0 for k in
                 ("width", "via", "drill", "edge", "gap", "annular", "hole_gap", "npth_gap", "mask"))
             and plan["via"] >= plan["drill"] + 2*plan["annular"], "invalid geometry rules")
    for net in plan["nets"]:
        name = net["net"]
        _require(isinstance(name, str) and name.strip() == name and name not in ("", "NC", "OPEN")
                 and net["pins"] and all(type(k) is int and k in (1, 2) for k in net["layers"]),
                 f"invalid or common NC net {name}")
        _require(not name.startswith(("NC/", "OPEN/")), f"{name} reserved for isolated pads")
    contacts = set(profile.get("assembly", {}).get("non_bom_features", []))
    for part in plan["parts"]:
        _template(part, contacts)


def _template(c, contacts):
    ref, kind = c["ref"], c["template"]
    _require(c.keys() <= {"ref", "template", "pose", "value", "footprint", "mpn", "fit", "locked",
                          "pins", "first", "locators", "box", "body_basis"}, f"{ref} unsupported part field")
    pins = {p["id"]: p for p in c["pins"]}
    holes = {p["id"]: p for p in c["locators"]}
    _require(kind in {"usb-c-12", "dual-emitter", "probe-5", "smd"} and pins and
             len(pins) == len(c["pins"]) and len(holes) == len(c["locators"])
             and not pins.keys() & holes.keys() and all(isinstance(s, str) and s and "." not in s
                 for s in [ref, *pins, *holes]) and c["first"] in pins, f"{ref} template inventory")
    _require(all(type(x) is int for x in c["box"] + c["pose"])
             and c["box"][0] < c["box"][2] and c["box"][1] < c["box"][3]
             and c["pose"][2] in (0, 90, 180, 270), f"{ref} body or pose")
    _require((ref in contacts) == (kind == "probe-5") and
             ((kind != "probe-5") or (c["fit"] is False and not c["mpn"])),
             f"{ref} probe assembly")
    for hole in holes.values():
        _require(set(hole) == {"id", "at", "diameter"} and type(hole["diameter"]) is int
                 and hole["diameter"] == 600, f"{ref} NPTH diameter")
        _pair(hole["at"], f"{ref} NPTH position")
    for num, p in pins.items():
        label = f"{ref}.{num}"
        hand = kind == "usb-c-12" and num in {"SH1", "SH2", "SH3", "SH4"}
        process = "HAND" if hand else "PROBE" if kind == "probe-5" else "TOP"
        terminal = "E" if kind == "dual-emitter" and num in ("E1", "E2") else num
        fields = {"id", "net", "at", "size", "shape", "terminal", "process"}
        if "paste_inset_um" in p:
            inset = p["paste_inset_um"]
            _require(process == "TOP" and c["fit"] is True and type(inset) is int
                     and 0 <= 2*inset < min(_pair(p["size"], label, size=True)),
                     f"{label} invalid paste inset")
            fields.add("paste_inset_um")
        isolated = p["net"] == ""
        if isolated:
            fields.add("isolation")
            _require(not hand and p.get("isolation") in (f"NC/{label}", f"OPEN/{label}"),
                     f"{label} missing isolation intent")
        _require(set(p) == (fields | {"slot"} if hand else fields) and p["process"] == process
                 and p["terminal"] == terminal, f"{label} physical pad / terminal / process")
        _pair(p["at"], f"{label} position")
        w, h = _pair(p["size"], f"{label} size", size=True)
        _require(p["shape"] in ("rect", "circle", "oval") and
                 (p["shape"] == "rect" or (p["shape"] == "circle") == (w == h)),
                 f"{label} shape")
        if hand:
            a, b = _pair(p["slot"], f"{label} slot", size=True)
            _require(a != b and p["shape"] != "circle" and
                     (p["shape"] == "rect" or (w > h) == (a > b)), f"{label} slot orientation")
    if kind != "usb-c-12":
        _require(not holes, f"{ref} unsupported locator on {kind}")
    if kind == "dual-emitter":
        _require(set(pins) == {"E1", "E2", "C"} and pins["E1"]["net"] ==
                 pins["E2"]["net"] == "GND" and pins["C"]["net"] not in ("GND", "")
                 and not pins["C"]["net"].startswith(("NC/", "OPEN/")),
                 f"{ref}.E1/E2/C two electrical terminals require separate lands")
    elif kind == "probe-5":
        _require(set(pins) == set("12345") and c["pose"][2] == 0 and c["first"] == "1",
                 f"{ref} probe count, orientation or origin")
        x, y = pins["1"]["at"]
        for i, net in enumerate(("V33", "SWDIO", "GND", "SWCLK", "NRST")):
            p = pins[str(i+1)]
            _require(p["at"] == [x + i*2540, y] and p["net"] == net,
                     f"{ref}.{i+1} probe pitch or net")
    elif kind == "usb-c-12":
        expected = {"A1+B12": "GND", "B1+A12": "GND", "A4+B9": "VBUS", "B4+A9": "VBUS",
                    "A5": "CC1", "B5": "CC2", **{f"SH{i}": "GND" for i in range(1, 5)}}
        expected.update({k: "" for k in ("B8", "B7", "A6", "A7", "B6", "A8")})
        _require(c["fit"] is True and len(holes) == 2 and pins.keys() == expected.keys(),
                 f"{ref} requires 12 SMT, 4 shell slots and 2 non-plated locators")
        for k, net in expected.items():
            _require(pins[k]["net"] == net and (net or pins[k]["isolation"] == f"NC/{ref}.{k}"),
                     f"{ref}.{k} connector net")


def land(pin, part, source, api, opening):
    from shapely import LineString, Point, box

    label = part["ref"] + "." + pin["id"]
    a = part["pose"][2]
    cx, cy = absolute(part, pin["at"])
    w, h = pin["size"]
    width, height = (h, w) if a % 180 else (w, h)
    bounds = [cx-width/2, cy-height/2, cx+width/2, cy+height/2]
    form = pin["shape"]
    _require(source == dict(id=label, net=pin["net"], shape=form, rect=bounds)
             and pin["net"] == api["net"], f"{label} absolute geometry or net")
    hand = pin["process"] == "HAND"
    print_land = part["fit"] and pin["process"] == "TOP"
    dw, dh = pin.get("slot", (0, 0))
    actual = api["shape"]
    symbol = {"rect": "RECT", "circle": "ELLIPSE", "oval": "OVAL"}[form]
    _require(all(_number(x) for x in [*api["center"], *actual[1:]])
             and actual == [symbol, *_display([w, h]), *([0] if form == "rect" else [])]
             and api["center"] == _display([cx, cy]) and api["plated"] is True
             and api["layer"] == (12 if hand else 1) and type(api["layer"]) is int
             and api["rotation"] == a and type(api["rotation"]) is int and
             api["hole"] == (["SLOT", *_display([dw, dh])] if hand else None),
             f"{label} API shape, hole or placement")
    ex = api["expansion"]
    mask, paste = ex["topSolderMask"], ex["topPasteMask"]
    _require(set(ex) == {"topSolderMask", "bottomSolderMask", "topPasteMask", "bottomPasteMask"}
             and all(_number(x) for x in ex.values())
             and mask == ex["bottomSolderMask"] and paste == ex["bottomPasteMask"]
             and abs(25.4*mask-opening) < .00000128
             and (abs(25.4*paste + pin.get("paste_inset_um", 0)) < .00000128
                  if print_land else min(w, h) + 50.8*paste <= 0),
             f"{label} mask expansion or paste suppression")
    x, y = cx/1000, cy/1000
    radius = 0
    if form == "rect":
        poly = box(*(v/1000 for v in bounds))
    else:
        radius = min(width, height)/2000
        dx, dy = max(0, width-height)/2000, max(0, height-width)/2000
        axis = Point(x, y) if form == "circle" else LineString([(x-dx, y-dy), (x+dx, y+dy)])
        poly = axis.buffer(radius, quad_segs=128)
    # Unique internal names detect a join between two otherwise anonymous
    # pads. No virtual net is added to the native netlist or route intent.
    return dict(uid=label, pin=pin["id"], terminal=pin["terminal"],
                net=pin["net"] or pin["isolation"], electrical_net=pin["net"],
                process=pin["process"], x=x, y=y, w=w/1000, h=h/1000, r=radius, angle=a,
                shape=form, poly=[list(v) for v in list(poly.exterior.coords)[:-1]],
                layers=[1, 2] if hand else [1], paste=print_land,
                pad_type="thru_hole" if hand else "smd", drill=min(dw, dh)/1000,
                drill_w=dw/1000, drill_h=dh/1000, plated=True,
                mask_expansion_mm=mask*.0254, paste_expansion_mm=paste*.0254,
                layer_names=(["F.Cu", "B.Cu", "F.Mask", "B.Mask"] if hand else
                             ["F.Cu", "F.Mask"] + (["F.Paste"] if print_land else [])))


def nominal(board):
    """Keep the physical inventory even for shared terminals and DNP."""
    from shapely import Polygon, STRtree

    pads = [p for c in board["components"] for p in c["pads"]]
    shapes = [Polygon(p["poly"]) for p in pads]
    terminals, rings, by_process = {}, {}, {}
    for i, j in zip(*STRtree(shapes).query(shapes, predicate="intersects")):
        if i < j:
            raise ValueError(f"land-v1: {pads[i]['uid']} and {pads[j]['uid']} lands touch or merge")
    for c in board["components"]:
        for p in c["pads"]:
            uid = p["uid"]
            terminal = c["ref"] + "." + p["terminal"]
            group = terminals.setdefault(terminal, dict(net=p["net"], pads=[]))
            _require(group["net"] == p["net"], f"{uid} mixed nets on {terminal}")
            group["pads"].append(uid)
            process = "DNP" if c["assembly"] == "dnp" else p["process"]
            by_process.setdefault(process, []).append(uid)
            if p["drill"]:
                # Centered aligned capsule in a rectangle or parallel capsule.
                # Minimum radial margin is attained on a side or an end.
                rings[uid] = min(p["w"]-p["drill_w"], p["h"]-p["drill_h"])/2
                _require(rings[uid] + 1e-12 >= board["rules"]["annular"],
                         f"{uid} annular ring below plan rule")
    return dict(terminals=terminals, processes=by_process, slot_annular_mm=rings,
                native_slots=len(rings), logical_terminals=len(terminals))
