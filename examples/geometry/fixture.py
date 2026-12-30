"""Create synthetic land-v1 input for emr inspect. Never run any EDA operation.

This reduced wiring coupon has no electronics function. The synthetic files
simulate capture fields for parser tests only. Neither templates nor operation
records are suitable for import or production.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from zipfile import ZipFile, ZipInfo


BOARD = "SyntheticLands"
VERSION = "4.1.128+synthetic"
EXPORTS = {"JLCEDA": "JLCEDA.net", "Protel2": "Protel2.net", "gerber": "gerber.zip",
           "default": "default.csv", "bom": "bom.csv", "mil": "mil.csv", "pnp": "pnp.csv"}
COLS = {
    "bom": "No.|Quantity|Designator|Manufacturer Part|Footprint|Name|Supplier Part|Add into BOM|EMR_Fitted|EMR_Revision",
    "default": "No.|Quantity|Comment|Designator|Footprint|Value|Manufacturer Part|Manufacturer|Supplier Part|Supplier",
    "pnp": "Designator|Device|Footprint|Mid X|Mid Y|Ref X|Ref Y|Pad X|Pad Y|Pins|Layer|Rotation|SMD|Comment|Value|Type|Supplier|Datasheet",
}
LAYERS = ("TOP", "BOTTOM", "TOP_SILK", "BOT_SILK", "TOP_SOLDER_MASK", "BOT_SOLDER_MASK",
          "TOP_PASTE_MASK", "BOT_PASTE_MASK", "TOP_ASSEMBLY", "BOT_ASSEMBLY", "OUTLINE",
          "MULTI", "DOCUMENT")
STRICT = dict(schStrict=True, pcbStrict=True, schDrc=[], drc=[], ratlines=dict(items=[], hasMore=False, total=0))
# Test text for the reader's operation inventory. Never executable.
SCRIPT = b"""throw new Error('Synthetic parser fixture, not a CLI script');
const schDrc = await eda.sch_Drc.check(true, false, true);
const schStrict = await eda.sch_Drc.check(true, false, false);
const drc = await eda.pcb_Drc.check(true, false, true);
const pcbStrict = await eda.pcb_Drc.check(true, false, false);
const ratlines = await eda.pcb_Document.getRatlines({limit:500});
"""


def text(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def dump(data):
    return text(data).encode()


def digest(data):
    return sha256(data).hexdigest()


def mil(n):
    return round(n/25.4, 7)


def display(*values):
    return [round(v/25.4, 1) for v in values]


def pin(num, net, x, y, w=800, h=800, shape="rect", process="TOP", terminal=None):
    return dict(id=num, net=net, at=[x, y], size=[w, h], shape=shape,
                process=process, terminal=terminal or num)


def part(ref, kind, x, y, a, pins, fit=True, locators=None):
    return dict(ref=ref, template=kind, pose=[x, y, a], value=ref+"-sample",
                footprint="Coupon-"+ref, mpn="" if ref == "J2" else "EXAMPLE-"+ref,
                fit=fit, locked=ref == "J1", pins=pins, first=pins[0]["id"], locators=locators or [],
                box=[min(p["at"][0] for p in pins)-500, min(p["at"][1] for p in pins)-500,
                     max(p["at"][0] for p in pins)+500, max(p["at"][1] for p in pins)+500])


def absolute(c, point):
    x, y, angle = c["pose"]
    dx, dy = point
    for _ in range(angle//90):
        dx, dy = -dy, dx
    return x+dx, y+dy


def transformed(c, p):
    x, y = absolute(c, p["at"])
    w, h = p["size"][::-1] if c["pose"][2] in (90, 270) else p["size"]
    return x, y, w, h


def plan_for(state):
    """One reduced P, M or D coupon, with separate feeder and ground routes."""
    if state not in ("P", "M", "D"):
        raise ValueError("use P, M or D")
    pins = []
    names = ("A1+B12", "A4+B9", "B8", "A5", "B7", "A6", "A7", "B6", "A8", "B5", "B4+A9", "B1+A12")
    nets = ("GND", "VBUS", "", "CC1", "", "", "", "", "", "CC2", "VBUS", "GND")
    for i, (k, name) in enumerate(zip(names, nets)):
        p = pin(k, name, i*1000-5500, -2000, 500, 1200)
        if not name:
            p["isolation"] = f"NC/J1.{k}"
        pins.append(p)
    for i in range(4):
        length = 2000 if i < 2 else 1700
        w, h = (length, 900) if i % 2 else (900, length)
        p = pin(f"SH{i+1}", "GND", i*5000-7500, 2000, w, h, "oval", process="HAND")
        p["slot"] = [w-300, h-300]
        pins.append(p)
    holes = [dict(id="NP1", at=[-7500, -2000], diameter=600),
             dict(id="NP2", at=[7500, -2000], diameter=600)]
    jx = 5000 if state == "P" else 7540
    probe = [pin(str(i+1), name, i*2540, 0, 1600, 1600, "circle", "PROBE")
             for i, name in enumerate(("V33", "SWDIO", "GND", "SWCLK", "NRST"))]
    parts = [part("J1", "usb-c-12", 10500, 7000, 0, pins, locators=holes),
             part("J2", "probe-5", jx, 18000, 0, probe, False),
             part("F1", "smd", 23000, 3000, 0, [pin("1", "VBUS", -1000, 0), pin("2", "V5F", 1000, 0)]),
             part("Q1", "dual-emitter", 25000, 13000, 180, [
                 pin("E1", "GND", 1000, 1000, terminal="E"), pin("E2", "GND", 1000, -1000, terminal="E"),
                 pin("C", "PRI", -1000, 0, 900, 1600)])]
    lines = []

    def route(net, *points, layer=1):
        for a, b in zip(points, points[1:]):
            lines.append(dict(net=net, a=list(a), b=list(b), width=200, layer=layer))

    route("GND", (3000, 9000), (3000, 7000), (5000, 7000), (16000, 7000), (16000, 5000))
    route("GND", (5000, 5000), (5000, 7000))
    route("GND", (3000, 9000), (8000, 9000), (13000, 9000), (18000, 9000), layer=2)
    route("GND", (18000, 9000), (18000, 10800), (24000, 10800), (24000, 12000), (24000, 14000))
    route("GND", (18000, 10800), (jx+5080, 10800), (jx+5080, 18000))
    route("VBUS", (6000, 5000), (6000, 3000), (15000, 3000), (22000, 3000))
    route("VBUS", (15000, 5000), (15000, 3000))
    if state != "P":
        fit = state == "M"
        parts += [part("Q2", "dual-emitter", 33000, 13000, 0, [
                      pin("E1", "GND", -1000, -1000, terminal="E"), pin("E2", "GND", -1000, 1000, terminal="E"),
                      pin("C", "AUX", 1000, 0, 900, 1600)], fit),
                  part("R8", "smd", 38000, 17000, 270,
                       [pin("1", "V33", -1000, 0, 650, 900), pin("2", "AUX", 1000, 0, 650, 900)], fit),
                  part("C7", "smd", 38000, 9000, 90,
                       [pin("1", "AUX", 1000, 0, 700, 900), pin("2", "GND", -1000, 0, 700, 900)], fit)]
        route("AUX", (34000, 13000), (38000, 13000), (38000, 16000))
        route("AUX", (38000, 13000), (38000, 10000))
        route("GND", (24000, 10800), (32000, 10800), (32000, 12000), (32000, 14000))
        route("GND", (18000, 9000), (18000, 8000), (38000, 8000))
        route("V33", (jx, 18000), (jx, 20000), (38000, 20000), (38000, 18000))
    pads, grouped = [], defaultdict(list)
    for c in parts:
        for p in c["pins"]:
            x, y, w, h = transformed(c, p)
            key = c["ref"] + "." + p["id"]
            pads.append(dict(id=key, shape=p["shape"], rect=[x-w/2, y-h/2, x+w/2, y+h/2], net=p["net"]))
            if p["net"]:
                grouped[p["net"]].append(key)
    return dict(id=BOARD, geometry="land-v1", layers=2, board=[0, 0, 42000, 24000],
                width=200, via=800, drill=300, edge=500, annular=150, hole_gap=250, npth_gap=300,
                mask=40, gap=150, parts=parts, pads=pads, lines=lines, vias=[], keepouts=[],
                nets=[dict(net=k, pins=v, layers=[1, 2]) for k, v in grouped.items()],
                pairs=[], loops=[], domains=[], protections=[])


class Records:
    def __init__(self):
        self.rows = []

    def add(self, tag, ident, **data):
        header = dict(type=tag, ticket=len(self.rows)+1)
        if ident is not None:
            header["id"] = ident
        self.rows.append(text(header)+"||"+text(data)+"|")

    def start(self, kind, uid, **meta):
        self.add("DOCHEAD", None, uuid=uid, docType=kind, editVersion="4.1.128", version="1", updateTime=1)
        self.add("META", "META", **meta)
        if kind in ("FOOTPRINT", "PCB"):
            self.add("CANVAS", "CANVAS", unit="mil", originX=0, originY=0)
            for i, role in enumerate(LAYERS, 1):
                self.add("LAYER", text(["LAYER", i]), layerType=role, layerName=role, use=True)

    def out(self):
        return ("\n".join(self.rows)+"\n").encode()


def footprint(c, pcb, mask):
    ref, angle = c["ref"], c["pose"][2]
    pcb.start("FOOTPRINT", "fp_"+ref, title=c["footprint"])
    pads, locators = [], []
    for p in c["pins"] + c["locators"]:
        num = p["id"]
        mechanical = "diameter" in p
        hole_type = "ROUND" if mechanical else "SLOT" if "slot" in p else None
        layer = 12 if hole_type else 1
        hole = shown = None
        if hole_type:
            dw, dh = [p["diameter"]]*2 if mechanical else p["slot"]
            hole = dict(holeType=hole_type, width=mil(dw), height=mil(dh))
            shown = [hole_type, *display(dw, dh)]
        shape = paste = None
        if not mechanical:
            w, h = p["size"]
            kind = {"circle": "ELLIPSE", "rect": "RECT", "oval": "OVAL"}[p["shape"]]
            shape = dict(padType=kind, width=mil(w), height=mil(h))
            if kind == "RECT":
                shape["radius"] = 0
            paste = mil(-p.get("paste_inset_um", 0)) if c["fit"] and p["process"] == "TOP" else -100
        ident = "land_"+num
        pcb.add("PAD", ident, num=num, layerId=layer, hole=hole, plated=not mechanical,
                defaultPad=shape, netName="", padType="NORMAL", specialPad=[], padOffsetX=0,
                padOffsetY=0, padAngle=0, relativeAngle=0, centerX=mil(p["at"][0]), centerY=mil(p["at"][1]),
                topSolderExpansion=mil(mask), bottomSolderExpansion=mil(mask),
                topPasteExpansion=paste, bottomPasteExpansion=paste)
        ex = dict(topSolderMask=mil(mask), bottomSolderMask=mil(mask), topPasteMask=paste, bottomPasteMask=paste)
        view = dict(id="board_"+ref+ident, number=num, layer=layer, plated=not mechanical,
                    hole=shown, center=display(*absolute(c, p["at"])), expansion=ex)
        if mechanical:
            locators.append(view)
        else:
            view.update(ref=ref, net=p["net"], shape=[kind, *display(w, h), *([0] if kind == "RECT" else [])],
                        rotation=angle)
            pads.append(view)
    return pads, locators


def tsv(columns, rows):
    return b"\xff\xfe" + ("\r\n".join([columns.replace("|", "\t"), *["\t".join(map(str, row))
                                                       for row in rows]]) + "\r\n").encode("utf-16-le")


def coordinates(c, unit):
    sites = [transformed(c, p) for p in c["pins"]]
    x1, y1, *_ = sites[0]
    mx = (min(x-w/2 for x, y, w, h in sites) + max(x+w/2 for x, y, w, h in sites))/2
    my = (min(y-h/2 for x, y, w, h in sites) + max(y+h/2 for x, y, w, h in sites))/2
    x, y, a = c["pose"]
    factor = 1000 if unit == "mm" else 25.4
    return [f"{n/factor:.5f}{unit}" for n in (mx, my, x, y, x1, y1)]


def capture(state, plan):
    files = {}
    project = "synthetic-reopen"
    pcb, sch, cfg = Records(), Records(), Records()
    cfg.start("SCH", "sch", title="Logic", board="board")
    sch.start("SCH_PAGE", "page", title="Coupon", schematic="sch")
    page = dict(uuid="page", name="Coupon", parentSchematicUuid="sch", parentSchematicName="Logic")
    info = dict(uuid="sch", name="Logic", parentBoardName=BOARD, parentProjectUuid=project)
    active = dict(uuid="pcb", name="Test", parentBoardName=BOARD, parentProjectUuid=project)
    board = dict(uuid="board", name=BOARD, pcb=active, schematic=info, parentProjectUuid=project)
    rb = dict(ready=True, synthetic=True, revision=state, project=project, boardName=BOARD,
              board=board, active=active, current=active, info=info, pageInfo=page,
              tab="pcb@"+project, pageTab="page@"+project, stable=dict(ok=True, timeout=False),
              settled=dict(ok=True, timeout=False), after=[], details=[], detail=[], wires=[],
              lines=[], vias=[], viaCount=0, copper=[], silk=[], boundaries=[], files=[],
              schSaved=None, pcbSaved=None, imported=None, **STRICT)
    rules = dict(netRule={n["net"]: {} for n in plan["nets"]})
    sheet = dict(components={}, projectId=project, designRule=rules)
    board_net = deepcopy(sheet)
    rows = defaultdict(list)
    protel, grouped = ["PROTEL NETLIST 2.0"], defaultdict(list)
    for c in plan["parts"]:
        c["details"], c["npth"] = footprint(c, pcb, plan["mask"])
    pcb.start("PCB", "pcb", title="Test", board="board")
    for net in plan["nets"]:
        pcb.add("NET", text(["NET", net["net"]]), netName=net["net"])
    for i, c in enumerate(plan["parts"]):
        ref, fit, fp = c["ref"], c["fit"], c["footprint"]
        x, y, a = c["pose"]
        value, name = c["value"], "Sample-"+ref
        device = dict(uuid="dev_"+ref, name="Dev-"+ref)
        part, symbol, uid = "board_"+ref, "symbol_"+ref, "part_"+ref
        props = {"Designator": ref, "Name": name, "Unique ID": uid, "Value": value,
                 "Device": device["uuid"], "DeviceName": device["name"], "Add into BOM": "yes" if fit else "no",
                 "EMR_Fitted": "yes" if fit else "no", "EMR_Revision": state, "Convert to PCB": "yes",
                 "Footprint": "fp_"+ref, "FootprintName": fp, "Manufacturer Part": c["mpn"]}
        pcb.add("COMPONENT", part, layerId=1, x=mil(x), y=mil(y), angle=a, locked=c["locked"],
                attrs={"Unique ID": uid, "DeviceName": text(device)})
        for q, (key, val) in enumerate(props.items()):
            mark = "mark_"+ref+str(q)
            attr = dict(parentId=part, layerId=3, key=key, value=val, valueVisible=False, keyVisible=False)
            if key == "Designator":
                sx, sy = mil((i+1)*4000), mil(22000)
                attr.update(valueVisible=True, x=sx, y=sy, fontSize=30, strokeWidth=4, angle=0, mirror=False,
                            reverse=False, locked=False, origin="CENTER_MIDDLE")
                rb["silk"].append(dict(ref=ref, id=mark, text=ref, x=sx, y=sy, height=30,
                                       width=4, align=5, rotation=0, visible=True, layer=3))
            pcb.add("ATTR", mark, **attr)
        for p in c["pins"]:
            pcb.add("PAD_NET", text(["PAD_NET", part, p["id"], "land_"+p["id"]]), padNet=p["net"])
        rb["detail"].extend(c.pop("details"))
        rb["after"].append(dict(ref=ref, id=part, name=name, mpn=c["mpn"], device=device, bom=fit,
                                locked=c["locked"], fp="fp_"+ref, position=[1, mil(x), mil(y), a],
                                pads=[p["id"] for p in c["pins"]], locators=c.pop("npth"),
                                padNets=[dict(padNumber=p["id"], net=p["net"]) for p in c["pins"]],
                                other=dict(props, Footprint=fp)))
        sch.add("COMPONENT", symbol, x=i*100, y=0)
        props["Symbol"] = "sym_"+ref
        for q, (key, val) in enumerate(props.items()):
            sch.add("ATTR", "symattr_"+ref+str(q), parentId=symbol, key=key, value=val)
        logical = {p["terminal"]: p["net"] for p in c["pins"]}
        physical = {p["id"]: p["net"] for p in c["pins"]}
        for data, mapping in ((sheet, logical), (board_net, physical)):
            data["components"][uid] = dict(props=props, pinInfoMap={
                k: dict(number=k, name=k, net=v) for k, v in mapping.items()})
        rb["details"].append(dict(ref=ref, id=symbol, unique=uid, mpn=c["mpn"], bom=fit, pcb=True,
                                  sym=dict(uuid=props["Symbol"], name="Logic-"+ref),
                                  fp=dict(uuid=props["Footprint"], name=fp),
                                  other=props, position=[i*100, 0], pins=[]))
        for j, (number, net) in enumerate(logical.items()):
            sx, sy = i*100, 50+j*20
            rb["details"][-1]["pins"].append(dict(number=number, name=number, x=sx, y=sy, noConnect=not net))
            if not net:
                continue
            wid = f"wire_{i}_{j}"
            sch.add("WIRE", wid, lineGroup=wid)
            sch.add("LINE", wid+"_l", lineGroup=wid, startX=sx, startY=sy, endX=sx+20, endY=sy)
            sch.add("ATTR", wid+"_n", parentId=wid, key="NET", value=net)
            rb["wires"].append(dict(id=wid, net=net, line=[sx, sy, sx+20, sy]))
            grouped[net].append(f"{ref}-{number} {device['name']}-{number} IN")
        if fit:
            n = str(len(rows["bom"])+1)
            rows["bom"].append([n, 1, ref, c["mpn"], fp, name, "", "yes", "yes", state])
            rows["default"].append([n, 1, name, ref, fp, value, c["mpn"], "", "", ""])
        for role, unit in (("pnp", "mm"), ("mil", "mil")):
            item = [ref, device["name"], fp, *coordinates(c, unit), len(c["pins"]), "T", a,
                    "Yes", name, value, "Sample", "", ""]
            rows[role].append(item)
            if fit and role == "pnp":
                rows["machine"].append(item)
        protel.append("[")
        attrs = {k: props[k] for k in ("Designator", "Unique ID", "EMR_Fitted", "Add into BOM",
                                       "EMR_Revision", "Value", "Name", "Manufacturer Part")}
        attrs.update(DESIGNATOR=ref, PARTTYPE=device["name"], Device=device["name"],
                     Symbol="Logic-"+ref, FOOTPRINT=fp)
        for key, val in attrs.items():
            protel.extend([key, val])
        protel.extend(["", "*", "]"])
    for j, (net, members) in enumerate(grouped.items()):
        protel.extend(["(", net, *members, ")"])
        if len(members) != 1:
            continue
        wire, = [w for w in rb["wires"] if w["net"] == net]
        x, y = wire["line"][2:]
        uid = "boundary_"+str(j)
        attrs = {"Designator": uid, "Unique ID": uid, "Symbol": uid, "Footprint": uid, "EMR_Boundary": net,
                 "Add into BOM": "no", "Convert to PCB": "no"}
        rb["boundaries"].append(dict(ref=uid, id=uid, unique=uid, pcb=False, bom=False, other=attrs,
                                     sym=dict(uuid=uid), fp=dict(uuid=uid), position=[x, y], pins=[dict(x=x, y=y)]))
        sch.add("COMPONENT", uid, x=x, y=y)
        for k, (key, val) in enumerate(attrs.items()):
            sch.add("ATTR", uid+"_"+str(k), key=key, value=val, parentId=uid)
    rb["pcbList"] = text(board_net)
    rb["sheetNetlist"] = text(sheet)
    for i, t in enumerate(plan["lines"]):
        uid = "track_"+str(i)
        a, b = [[mil(v) for v in p] for p in [t["a"], t["b"]]]
        pcb.add("LINE", uid, netName=t["net"], layerId=t["layer"], width=mil(t["width"]), locked=False,
                startX=a[0], startY=a[1], endX=b[0], endY=b[1])
        rb["lines"].append(dict(id=uid, layer=t["layer"], net=t["net"], width=mil(t["width"]),
                                start=a, end=b, locked=False))
    x, y, u, v = map(mil, plan["board"])
    path = [x, y, "L", x, v, u, v, u, y, x, y]
    pcb.add("POLY", "outline", layerId=11, netName="", width=5, locked=True, path=path)
    rb["outline"] = [dict(id="outline", layer=11, net=None, width=5, locked=True, points=path)]
    profile = dict(boards={"board": dict(uuid="board", title=BOARD)},
                   pcbs={"pcb": dict(uuid="pcb", board="board", title="Test", version="1", updateTime=1)},
                   schematics={"sch": dict(uuid="sch", board="board", name="Logic")},
                   sheets={"page": dict(uuid="page", schematic_uuid="sch", title="Coupon")})
    files["project/project.eprj3"] = dump(dict(format="folder", pcb_count=1, profile=profile, synthetic=True))
    files["project/pcb/Test.epcb2"] = pcb.out()
    files["project/sch/Logic/Logic.ecfg"] = cfg.out()
    files["project/sch/Logic/Coupon.esch2"] = sch.out()
    files["JLCEDA.net"] = dump(sheet)
    files["Protel2.net"] = ("\n".join(protel)+"\n").encode()
    for name, values in rows.items():
        files[name+".csv"] = tsv(COLS.get(name, COLS["pnp"]), values)
    return files, rb


ROUND_RECT = (
    "%AMRoundRect*1,1,$1,$2,$3*1,1,$1,$4,$5*1,1,$1,0-$2,0-$3*1,1,$1,0-$4,0-$5*"
    "20,1,$1,$2,$3,$4,$5,0*20,1,$1,$4,$5,0-$2,0-$3,0*20,1,$1,0-$2,0-$3,0-$4,0-$5,0*"
    "20,1,$1,0-$4,0-$5,$2,$3,0*4,1,4,$2,$3,$4,$5,0-$2,0-$3,0-$4,0-$5,$2,$3,0*%"
)


def aperture(shape, w, h, extra):
    if shape == "rect" and extra:
        return f"RoundRect,{extra/500}X{-w/2000}X{h/2000}X{w/2000}X{h/2000}"
    if shape == "circle":
        return f"C,{(w+2*extra)/1000}"
    return f"{'O' if shape == 'oval' else 'R'},{(w+2*extra)/1000}X{(h+2*extra)/1000}"


class Plot:
    def __init__(self, label):
        self.label = label
        self.operations = []
        self.tools = {}

    def draw(self, tool, start, end=None):
        no = self.tools.setdefault(tool, len(self.tools)+10)
        self.operations.append(f"G54D{no}*")
        command = "02" if end else "03"
        self.operations.append(f"G01X{start[0]*100}Y{start[1]*100}D{command}*")
        if end:
            self.operations.append(f"G01X{end[0]*100}Y{end[1]*100}D01*")

    def out(self):
        commands = [f"G04 Layer: {self.label}*", "G04 Synthetic parser test*",
                    "%FSLAX45Y45*%", "%MOMM*%"]
        if any(k.startswith("RoundRect") for k in self.tools):
            commands.append(ROUND_RECT)
        commands.extend(f"%ADD{i}{k}*%" for k, i in self.tools.items())
        return "\n".join([*commands, *self.operations, "M02*", ""])


def drill_point(x, y):
    return f"X{x/1000:.5f}Y{y/1000:.5f}"


def drill(plated, tools):
    label = "PTH_Through" if plated else "NPTH_Through"
    kind = "PLATED" if plated else "NON_PLATED"
    data = ["M48", f";TYPE={kind}", f";Layer: {label}", "METRIC,LZ,0000.00000"]
    ops = ["%", "G05", "G90"]
    for i, (d, paths) in enumerate(tools.items(), 1):
        data.append(f"T{i}C{d/1000:.5f}")
        ops.extend([f"T{i}", *paths])
    return "\n".join([*data, *ops, "M30", ""])


def artwork(plan):
    names = {"GTL": ("TopLayer", "TOP"), "GBL": ("BottomLayer", "BOTTOM"),
             "GTS": ("TopSolderMaskLayer", "TOP_SOLDER_MASK"), "GBS": ("BottomSolderMaskLayer", "BOT_SOLDER_MASK"),
             "GTO": ("TopSilkscreenLayer", "TOP_SILK"), "GBO": ("BottomSilkscreenLayer", "BOT_SILK"),
             "GTP": ("TopPasteMaskLayer", "TOP_PASTE_MASK"), "GKO": ("BoardOutlineLayer", "OUTLINE")}
    plots = {k: Plot(label) for k, (_, label) in names.items()}
    pth, npth = defaultdict(list), defaultdict(list)
    for i, c in enumerate(plan["parts"], 1):
        plots["GTO"].draw("C,0.10", (i*4000-500, 22000), (i*4000+500, 22000))
        for p in c["pins"]:
            x, y, w, h = transformed(c, p)
            tool = aperture(p["shape"], w, h, 0)
            mask = aperture(p["shape"], w, h, plan["mask"])
            plots["GTL"].draw(tool, (x, y))
            plots["GTS"].draw(mask, (x, y))
            if p["process"] == "HAND":
                plots["GBL"].draw(tool, (x, y))
                plots["GBS"].draw(mask, (x, y))
                a, b = p["slot"][::-1] if c["pose"][2] % 180 else p["slot"]
                dx, dy = max(a-b, 0)/2, max(b-a, 0)/2
                pth[min(a, b)].append(drill_point(x-dx, y-dy)+"G85"+drill_point(x+dx, y+dy))
            elif p["process"] == "TOP" and c["fit"]:
                reduction = p.get("paste_inset_um", 0)*2
                plots["GTP"].draw(aperture(p["shape"], w-reduction, h-reduction, 0), (x, y))
        for p in c["locators"]:
            xy = absolute(c, p["at"])
            npth[p["diameter"]].append(drill_point(*xy))
            for layer in ("GTS", "GBS"):
                plots[layer].draw(aperture("circle", p["diameter"], p["diameter"], plan["mask"]), xy)
    for t in plan["lines"]:
        plots["GTL" if t["layer"] == 1 else "GBL"].draw("C,"+str(t["width"]/1000), t["a"], t["b"])
    x, y, u, v = plan["board"]
    frame = [(x, y), (x, v), (u, v), (u, y), (x, y)]
    for a, b in zip(frame, frame[1:]):
        plots["GKO"].draw("C,0.127", a, b)
    result = {"Drill_PTH_Through.DRL": drill(True, pth), "Drill_NPTH_Through.DRL": drill(False, npth)}
    result.update({f"Gerber_{names[k][0]}.{k}": p.out() for k, p in plots.items()})
    return result


def archive(plots):
    stream = BytesIO()
    with ZipFile(stream, "w") as out:
        for name, data in plots.items():
            out.writestr(ZipInfo(name), data)
    return stream.getvalue()


def make(state="D", *, on_plan=None, on_plots=None, on_capture=None):
    """Make even the fault injections self-consistent at the digest layer."""
    plan = plan_for(state)
    if on_plan:
        on_plan(plan)
    files, rb = capture(state, deepcopy(plan))
    plots = artwork(plan)
    if on_plots:
        on_plots(plots)
    files["gerber.zip"] = archive(plots)
    if on_capture:
        on_capture(files, rb, plan)
    files["plan.json"] = dump(plan)
    rb["plan_sha256"] = digest(files["plan.json"])
    save = deepcopy(rb)
    save.update(project="synthetic-save", pcbSaved=True)
    for key in ("active", "info", "board"):
        save[key]["parentProjectUuid"] = save["project"]
    rb["files"] = [dict(key=k, size=len(files[name]), prefix=files[name][:8].hex(), sha256=digest(files[name]))
                   for k, name in EXPORTS.items()]
    files["readback.json"] = dump(rb)
    files["evidence/save.json"] = dump(save)
    project = {k[8:]: digest(v) for k, v in files.items() if k.startswith("project/")}
    proof = dict(schema="native-v1", case=state, version=VERSION, parent=None, parent_project=None,
                 synthetic=True, release=False)
    for stage in ("save", "reopen"):
        script, args = f"evidence/{stage}.js", f"evidence/{stage}-args.json"
        action = "place" if stage == "save" else "capture"
        params = dict(project="project/project.eprj3", action=action, board="board", pcb="pcb",
                      sch="sch", page="page", title="Test", plan_sha256=rb["plan_sha256"],
                      schematic="Logic", sheet="Coupon", refs=",".join(sorted(c["ref"] for c in rb["after"])))
        if stage == "save":
            params["plan"] = plan
        files[args], files[script] = dump(params), SCRIPT
        proof[stage] = dict(version=VERSION, closed=True, action=action, input_project=project, project=project,
                            operation=script, args=args, pcbSaved=True if stage == "save" else None,
                            imported=None, schSaved=None, exit=0, **STRICT)
    proof["files"] = {k: digest(v) for k, v in files.items()}
    files["proof.json"] = dump(proof)
    return files


def write(root, state="D", **options):
    files = make(state, **options)
    root = Path(root)
    root.mkdir(parents=True, exist_ok=False)
    for name, value in files.items():
        path = root / "native" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(value)
    spec = dict(schema="inspect-v1", board=BOARD, revision=state, units="mm", native="native",
                profile={"assembly": {"non_bom_features": ["J2"]}}, options={}, synthetic=True,
                proof_sha256=digest(files["proof.json"]))
    manifest = root/"inspect.json"
    manifest.write_bytes(dump(spec))
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("state", choices=("P", "M", "D"))
    parser.add_argument("destination", help="New, dedicated destination directory")
    options = parser.parse_args()
    print(write(options.destination, options.state))
