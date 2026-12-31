"""Strict, offline compilation. No editor or geometry dependencies here."""
import json
import math
import re
from build_eda import require, write


def fields(obj, required, optional=()):
    require(type(obj) is dict and set(required) <= obj.keys() <= set(required) | set(optional),
            "缺失或未知字段，请核对 " + ", ".join(required))


def label(x):
    require(isinstance(x, str) and re.fullmatch(r"[A-Za-z0-9_+.-]{1,80}", x), "无效标识")
    return x


def quantity(x, low=0, high=1000):
    require(type(x) in (float, int) and low <= x <= high and math.isfinite(x), "数值越界")
    return x


def point(p, size):
    require(isinstance(p, list) and len(p) == 2, "坐标应为一对毫米数")
    return [quantity(n, 0, m) for n, m in zip(p, size)]


def unique(xs):
    require(isinstance(xs, list) and len({label(x) for x in xs}) == len(xs), "清单重复或格式错误")
    return set(xs)


def layer(n, valid):
    require(type(n) is int and n in valid, "无效层号")


def validate_locks(locks, refs, tracks):
    fields(locks, ["refs", "tracks"])
    require(unique(locks["refs"]) <= refs and unique(locks["tracks"]) <= tracks, "锁定对象不存在")


def compile_board(b):
    fields(b, ["size", "layers", "parts", "tracks", "vias", "pours", "locks", "holes", "radius"], ["zones", "frame"])
    require(b.get("frame", "blank") == "blank", "新建工程只支持空白图框")
    size = point(b["size"], [1000, 1000])
    require(min(size) >= 1, "板框过小")
    quantity(b["radius"], 0, min(size)/2)
    layer(b["layers"], (2, 4))
    copper = (1, 2, 15, 16) if b["layers"] == 4 else (1, 2)
    for key in ("parts", "tracks", "vias", "pours", "holes"):
        require(type(b[key]) is list, "需要数组 " + key)
    def inside(x, y, d=0):
        r = b["radius"]
        dx, dy = max(0, r-x, x-size[0]+r), max(0, r-y, y-size[1]+r)
        require(math.hypot(dx, dy) <= r-d or (r < d and dx == dy == 0 and
                min(x, y, size[0]-x, size[1]-y) >= d), "超出圆角板框")
    for row in b["holes"]:
        require(type(row) is list and len(row) == 3, "安装孔格式")
        x, y = point(row[:2], size)
        require(quantity(row[2], .1) / 2 < min(x, y, size[0]-x, size[1]-y), "安装孔出界")
        inside(x, y, row[2]/2)
    zones = b.get("zones", {})
    require(type(zones) is dict, "分区格式")
    for name, bounds in zones.items():
        label(name)
        require(type(bounds) is list and len(bounds) == 2, "分区边界")
        lo, hi = [point(p, size) for p in bounds]
        require(all(x < y for x, y in zip(lo, hi)), "分区为空")
    refs, nets, ids, positions = set(), set(), set(), set()
    for c in b["parts"]:
        fields(c, ["ref", "at", "layer", "angle", "nets"],
               ["zone", "lcsc", "pads", "value", "footprint", "terminals"])
        ref = label(c["ref"])
        require(re.fullmatch(r"[A-Za-z]+[1-9][0-9]*", ref) and ref not in refs, "位号错误或重复")
        refs.add(ref)
        layer(c["layer"], (1, 2))
        quantity(c["angle"], -360, 360)
        pos = (*point(c["at"], size), c["layer"])
        require(pos not in positions, "同面中心重叠")
        positions.add(pos)
        inside(*pos[:2])
        if "zone" in c:
            lo, hi = zones[label(c["zone"])]
            require(all(l <= x <= h for l, x, h in zip(lo, c["at"], hi)), "器件越区")
        require(type(c["nets"]) is dict and c["nets"], "器件缺少脚网")
        for pin, net in c["nets"].items():
            label(pin)
            nets.add(label(net))
        if "terminals" in c:
            terminals = c["terminals"]
            require(type(terminals) is dict and terminals.keys() == c["nets"].keys(),
                    "端子表必须覆盖全部脚号 " + ref)
            for pin, entry in terminals.items():
                fields(entry, ["name", "net"])
                label(entry["name"])
                require(entry["net"] == c["nets"][pin], "端子网络或极性不符 " + ref + "." + pin)
        if "lcsc" in c:
            require(re.fullmatch(r"C[1-9][0-9]{0,14}", label(c["lcsc"])), "无效 C 编号")
        if "footprint" in c:
            label(c["footprint"])
        if "value" in c:
            require(isinstance(c["value"], str) and c["value"].strip(), "参数错误")
        if "pads" in c:
            require(type(c["pads"]) is dict and c["pads"].keys() == c["nets"].keys(), "标准焊盘与脚号不符")
            for pad in c["pads"].values():
                fields(pad, ["offset", "size", "shape"])
                require(pad["shape"] in ("RECT", "ELLIPSE") and min(point(pad["size"], size)) > 0, "标准焊盘形状")
                require(isinstance(pad["offset"], list) and len(pad["offset"]) == 2, "标准焊盘偏移")
                for v in pad["offset"]:
                    quantity(v, -1000)
        require("pads" in c or "lcsc" in c, "缺料号和标准焊盘")
    require(refs, "没有器件")
    for row in b["tracks"] + b["vias"] + b["pours"]:
        require(type(row) is dict and label(row["net"]) in nets, "未声明网络")
    for t in b["tracks"]:
        fields(t, ["id", "start", "end", "layer", "net", "width"])
        require(label(t["id"]) not in ids and t["id"] not in refs, "重复线号")
        ids.add(t["id"])
        layer(t["layer"], copper)
        quantity(t["width"], .001)
        require(point(t["start"], size) != point(t["end"], size), "零长线")
    for v in b["vias"]:
        fields(v, ["at", "net", "hole", "diameter"])
        x, y = point(v["at"], size)
        inside(x, y, quantity(v["diameter"])/2)
        require(quantity(v["hole"], .001) < quantity(v["diameter"], .001)
                < 2*min(x, y, size[0]-x, size[1]-y), "过孔尺寸或位置")
    names = set()
    for p in b["pours"]:
        fields(p, ["name", "net", "layer", "inset", "width"], ["cornerCut"])
        require(label(p["name"]) not in names, "重复铺铜名")
        names.add(p["name"])
        layer(p["layer"], copper)
        quantity(p["width"], .001)
        require(quantity(p["inset"]) < min(size)/2, "铺铜为空")
        if "cornerCut" in p:
            cut = quantity(p["cornerCut"])
            require(p["inset"] < cut < min(size)/2, "铺铜角部切口越界")
            for v in b["vias"]:
                for x, y in (v["at"], [m-u for m,u in zip(size,v["at"])]):
                    require(math.hypot(max(x-cut, 0), max(y-cut, 0)) > v["diameter"]/2,
                            "铺铜角部切口触及过孔")
    validate_locks(b["locks"], refs, ids)
    fallback(b)
    return b


def preflight(b, out):
    from circuit import run
    components = {}
    for p in b["parts"]:
        props = {"Designator": p["ref"], "Footprint": p.get("footprint",""), "Name": p.get("lcsc", "standard"),
                 "Value": p.get("value", ""), "EMR_Fitted": "yes", "Add into BOM": "yes"}
        components[p["ref"]] = dict(props=props, pinInfoMap={
            pin: dict(number=pin, net=net, name=p.get("terminals", {}).get(pin, {}).get("name"))
            for pin, net in p["nets"].items()})
    path = out/"preflight.net"
    write(path, dict(version="2.0.0", components=components))
    import csv
    bom = out/"preflight.csv"
    with bom.open("x", encoding="utf8", newline="") as f:
        rows = csv.writer(f)
        rows.writerow(["Designator","Footprint","Value","EMR_Fitted","X_mm","Y_mm"])
        for p in b["parts"]:
            rows.writerow([p["ref"],p.get("footprint",""),p.get("value",""),"yes",*p["at"]])
    result = run(path, bom, 5.)
    write(out/"preflight.json", result)
    return result


def compile_revision(spec, board):
    require(not board.plots and all(t["source"] is not None for t in board.tracks.values()),
            "请单独指定原生工程目录，移出 CAM")
    fields(spec, ["move", "reroute", "dnp", "rebuild", "locks"])
    require(type(spec["move"]) is dict and type(spec["reroute"]) is dict and spec["rebuild"] is True,
            "改版单需要位号、线号映射并重铺")
    edited = set(spec["move"]) | unique(spec["dnp"])
    changed = set(spec["reroute"])
    require(edited <= board.poses.keys() and changed <= board.tracks.keys(), "未知改版对象")
    validate_locks(spec["locks"], board.poses.keys(), board.tracks.keys())
    refs = set(spec["locks"]["refs"]) | {r for r in board.poses if board.refs[r]["native"][1].get("locked")}
    tracks = set(spec["locks"]["tracks"]) | {k for k, t in board.tracks.items() if t["source"].get("locked")}
    require(not (edited & refs or changed & tracks), "改动命中锁定对象")
    for r in edited:
        if r in spec["dnp"]:
            require(board.poses[r][1] == "T", "仅允许撤顶面件")
    targets = {board.refs[r]["native"][2]["Footprint"] for r in spec["dnp"]}
    require(all(r in spec["dnp"] or board.refs[r]["native"][2]["Footprint"] not in targets
                for r in board.poses), "禁止误改共用封装")
    boxes = [v["path"] for k,v in board.other.items() if k.startswith("POLY/")
             and v.get("layerId") == 11 and v.get("path", [])[:1] == ["R"]]
    positions = []
    for r, (old, face, _) in board.poses.items():
        pos = spec["move"].get(r, old)
        if r in spec["move"]:
            point(pos, [1000, 1000])
            if len(boxes) == 1 and boxes[0][5] == 0:
                x,y,w,h = (n*.0254 for n in boxes[0][1:5])
                require(x <= pos[0] <= x+w and y-h <= pos[1] <= y, "移件出界")
        require(not any(s == face and math.dist(p, pos) < .002 for p,s in positions), "同面元件中心重叠")
        positions.append((pos,face))
    for seg in spec["reroute"].values():
        require(type(seg) is list and len(seg) == 2 and
                point(seg[0], [1000, 1000]) != point(seg[1], [1000, 1000]), "改线需要不同两端点")
    # Protect every untouched reference even if not explicitly named in the spec.
    return dict(spec, locks=dict(refs=sorted(board.poses.keys()-edited), tracks=sorted(tracks)))


def execute(args):
    from emr import _object, _nonfinite
    from build_eda import produce
    def no_links(path):
        for p in (path, *path.parents):
            require(not p.is_symlink() and not getattr(p, "is_junction", lambda: False)(), "路径不允许链接或联接点")
    no_links(args.out.absolute())
    out = args.out.resolve()
    path = args.input if args.action == "build" else args.spec
    data = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_object,
                      parse_constant=_nonfinite)
    source = None
    if args.action == "build":
        plan = compile_board(data)
    else:
        from emrgeo.discovery import discover
        no_links(args.input.absolute())
        source = args.input.resolve()
        require(source.is_dir() and not out.is_relative_to(source), "需要独立输出和原工程目录")
        require(len(list(source.glob("*.eprj3"))) == 1, "工程目录应恰有一个 .eprj3")
        for p in source.rglob("*"):
            require(not p.is_symlink() and not getattr(p, "is_junction", lambda: False)(), "禁止工程链接")
            if p.is_file():
                require(p.suffix.lower() in {".eprj3", ".epcb2", ".esch2", ".ecfg", ".epan2"},
                        "原生工程目录混有外部文件")
        parent = discover(source)
        require(parent.native and parent.index and len(parent.index["profile"]["pcbs"]) == 1 and not parent.issues, "原生工程解析不完整")
        plan = compile_revision(data, parent)
    out.mkdir(parents=True)
    write(out/"plan.json", plan)
    result = dict(action=args.action, release=False, dry_run=not args.run_eda)
    if not source:
        write(out/"fallback.json", fallback(plan))
        result["circuit"] = preflight(plan, out)
        result["geometry_only"] = [c["ref"] for c in plan["parts"] if "lcsc" not in c]
        if result["circuit"]["status"] == "error":
            return dict(result, status="fail"), 1
    if not args.run_eda:
        return dict(result, status="planned"), 0
    require(not result.get("geometry_only"), "离线焊盘仅作几何计划，不能声明真库落盘")
    return produce(out, source, plan, result)


def fallback(b):
    """Transform explicit pad geometry only. It never acquires library identity."""
    lands = []
    w, h = b["size"]
    radius = b["radius"]
    for c in b["parts"]:
        angle = math.radians(c["angle"])
        cs, sn = math.cos(angle), math.sin(angle)
        def transform(x, y):
            if c["layer"] == 2:
                y = -y
            return [round(c["at"][0]+cs*x-sn*y, 8), round(c["at"][1]+sn*x+cs*y, 8)]
        for pin, pad in c.get("pads", {}).items():
            x, y = pad["offset"]
            dx, dy = pad["size"]
            box = [transform(x+i*dx/2, y+j*dy/2) for i in (-1, 1) for j in (-1, 1)]
            for u, v in box:
                gap = math.hypot(max(0, radius-u, u-w+radius), max(0, radius-v, v-h+radius))
                require(gap <= radius, "焊盘包围盒越过板框")
            require(not any(item["layer"] == c["layer"] and item["at"] == transform(x,y)
                            for item in lands), "标准焊盘中心重叠")
            lands.append(dict(ref=c["ref"], pin=pin, net=c["nets"][pin], layer=c["layer"],
                              shape=pad["shape"], size=pad["size"], at=transform(x,y),
                              angle=c["angle"], corners=box))
    return dict(library=False, purpose="仅离线或缺库时的标准焊盘几何比选，不可代替真库落盘", pads=lands)

