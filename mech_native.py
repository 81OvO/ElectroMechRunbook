"""Read one JLCEDA Pro folder PCB without starting an editor or a CLI."""

from collections import defaultdict
from hashlib import sha256
from math import atan2, degrees, hypot

from mech import fields, loads, name, need, number, rotate, vector


def mm(x):
    return round(number(x)*0.0254, 8)


def documents(raw):
    docs = {}
    active = None
    for line in raw.decode("utf-8-sig").splitlines():
        if not line.strip():
            continue
        left, right = line.split("||", 1)
        head = loads(left)
        kind = head["type"]
        obj = loads(right.removesuffix("|") or "null")
        if kind == "DOCHEAD":
            key = obj["docType"], obj["uuid"]
            need(key not in docs, "重复文档")
            active = docs[key] = defaultdict(dict)
        else:
            need(active is not None)
            uid = head["id"]
            # A journal overrides earlier records by primitive type and id.
            if obj is None:
                active[kind].pop(uid, None)
            else:
                active[kind][uid] = obj
    return docs


def contour(pcb, notes):
    items = [r for r in pcb["POLY"].values() if r["layerId"] == 11]
    need(len(items) == 1 and not any(r.get("layerId") == 11 for k in ("LINE","ARC","CIRCLE")
                                    for r in pcb[k].values()), "需单一板框 POLY，复杂板框请另给布局提取物")
    path = items[0]["path"]
    if path[0] == "R":
        _, x, y, w, h, angle, r = path
        need(angle == 0 and w > 0 and h > 0, "不支持该矩形板框")
        if r:
            notes.add("圆角板框按外接矩形，圆角附近孔边待核")
        return [[mm(a), mm(b)] for a,b in ((x,y-h), (x+w,y-h), (x+w,y), (x,y))]
    need(path[2] == "L" and len(path) % 2 and path[-2:] == path[:2], "板框须为闭合直线多边形")
    values = path[:2] + path[3:-2]
    return [[mm(x), mm(y)] for x,y in zip(values[::2], values[1::2])]


def extract(path, raw, case, hashes, warnings):
    index = None
    if path.suffix.lower() == ".eprj3":
        data = loads(raw.decode("utf-8-sig"))
        index = data["profile"]["pcbs"]
        files = list((path.parent/"pcb").glob("*.epcb2"))
        need(data["format"] == "folder" and len(index) == len(files) == 1, "仅支持单板文件夹工程")
        raw = files[0].read_bytes()
        hashes["pcb"] = sha256(raw).hexdigest()
    docs = documents(raw)
    keys = [k for k in docs if k[0] == "PCB"]
    need(len(keys) == 1, "需唯一 PCB 文档")
    pcb, uid = docs[keys[0]], keys[0][1]
    if index is not None:
        need(index[uid]["uuid"] == uid, "板图与索引 UUID 不符")
    notes = set()
    outline = contour(pcb, notes)
    holes, components, pads, copper = [], [], [], []
    parts = case.pop("parts", {})
    need(isinstance(parts, dict))
    layers = {1, 2}
    for layer_key, layer in pcb["LAYER"].items():
        if layer["layerType"] in ("SIGNAL", "PLANE"):
            key = loads(layer_key)
            need(key[0] == "LAYER" and key[1] == layer.get("layerId", key[1]), "内层标识不符")
            layers.add(key[1])
    attrs = defaultdict(dict)
    for a in pcb["ATTR"].values():
        if a["key"] in ("Designator", "Footprint", "EMR_Fitted"):
            group = attrs[a["parentId"]]
            need(a["key"] not in group, "元件属性重复")
            group[a["key"]] = a["value"]

    def pad(row, label, ox=0, oy=0, angle=0, flip=1):
        dx, dy = rotate(mm(row["centerX"]), flip*mm(row["centerY"]), angle)
        hole = row.get("hole")
        if hole and row.get("plated") is False:
            need(hole["holeType"] == "ROUND" and hole["width"] == hole["height"], "非圆孔请用提取物")
            holes.append(dict(x=ox+dx, y=oy+dy, diameter=mm(hole["width"])))
            return
        obj = dict(id=label, x=ox+dx, y=oy+dy)
        shape = row["defaultPad"]
        w, h = mm(shape["width"]), mm(shape["height"])
        if (row.get("specialPad") or row.get("padOffsetX") or row.get("padOffsetY")
                or shape.get("radius")):
            notes.add("异形、偏移或圆角焊盘按标称中心与外形，需复核实际铜边")
        if shape["padType"] == "ELLIPSE" and w == h:
            obj.update(diameter=w)
        elif shape["padType"] in ("RECT", "OVAL", "ELLIPSE"):
            obj.update(w=w, d=h, angle=angle+flip*number(row["padAngle"]))
            if shape["padType"] != "RECT":
                notes.add("非圆长焊盘按矩形包络，需复核实际铜边")
        else:
            notes.add("存在未解析焊盘，需用提取物复核禁布")
            return
        pads.append(obj)

    def trace(line, label, ox=0, oy=0, angle=0, flip=1):
        if line["layerId"] not in layers:
            return
        x, y, a, b, w = [mm(line[k]) for k in ("startX", "startY", "endX", "endY", "width")]
        dx, dy = rotate((x+a)/2, flip*(y+b)/2, angle)
        copper.append(dict(id=label, x=ox+dx, y=oy+dy, w=hypot(x-a,y-b)+w,
                           d=w, radius=w/2, angle=angle+flip*degrees(atan2(b-y, a-x))))

    for cid, comp in pcb["COMPONENT"].items():
        row = dict(comp.get("attrs", {}))
        row.update(attrs[cid])
        ref = name(row["Designator"])
        x, y, angle = mm(comp["x"]), mm(comp["y"]), number(comp["angle"])
        side = {1:"top", 2:"bottom"}[comp["layerId"]]
        flip = 1 if side == "top" else -1
        entry = parts.pop(ref, {})
        fields(entry, "", "w d height radius allowance facing offset")
        dx, dy = vector(entry.pop("offset", [0,0]))
        dx, dy = rotate(dx, flip*dy, angle)
        components.append(dict(ref=ref, x=x+dx, y=y+dy, side=side, angle=angle, **entry))
        if row.get("EMR_Fitted", "yes") != "yes":
            notes.add("未明确实装的元件仍按占位核对，装配状态待核")
        footprint = docs.get(("FOOTPRINT", row.get("Footprint")))
        if not footprint or not footprint["PAD"]:
            notes.add("缺少封装焊盘，需用提取物复核禁布")
        if footprint:
            for i, land in enumerate(footprint["PAD"].values(), 1):
                pad(land, f"{ref}.{i}", x, y, angle, flip)
            for i, line in enumerate(footprint["LINE"].values(), 1):
                trace(line, f"{ref}.LINE{i}", x, y, angle, flip)
            if (any(footprint[k] for k in ("VIA", "POUR", "POURED", "SOLIDREGION")) or
                    any(row.get("layerId") in layers for k in ("POLY","FILL","ARC","CIRCLE","REGION")
                        for row in footprint[k].values())):
                notes.add("封装含未解析的铜图元，需补充实际铜区提取物")
    need(not parts, "补充尺寸中存在不属于本板的位号")
    for i, land in enumerate(pcb["PAD"].values(), 1):
        pad(land, f"PAD{i}")
    holes.sort(key=lambda h: (h["x"], h["y"]))
    for i, hole in enumerate(holes, 1):
        hole["id"] = f"H{i}"
    for i, line in enumerate(pcb["LINE"].values(), 1):
        trace(line, f"LINE{i}")
    for i, via in enumerate(pcb["VIA"].values(), 1):
        copper.append(dict(id=f"VIA{i}", x=mm(via["centerX"]), y=mm(via["centerY"]),
                           diameter=mm(via["viaDiameter"])))
    if any(pcb[k] for k in ("FILL", "POUR", "POURED", "ARC", "REGION", "SOLIDREGION", "CIRCLE")) or any(
            p["layerId"] in layers for p in pcb["POLY"].values()):
        notes.add("铺铜、填充或其他曲线未核，需补充实际铜区提取物")
    warnings.extend(sorted(notes))
    return dict(outline=outline, components=components, holes=holes, pads=pads, copper=copper,
                thickness=case.pop("thickness"))
