"""只读本例的公制 Gerber 和 Excellon。按正负顺序合并，所有绘图坐标保留为毫米。"""
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
from itertools import groupby
import math
import re
from zipfile import ZipFile

from shapely import GeometryCollection, LineString, Point, Polygon, box, union_all


GRID = 1e-5
SAG = 2e-6
LAYERS = {
    "GTL": "TOP", "GBL": "BOTTOM", "GTO": "TOP_SILK", "GBO": "BOT_SILK",
    "GTS": "TOP_SOLDER_MASK", "GBS": "BOT_SOLDER_MASK", "GTP": "TOP_PASTE_MASK",
    "GBP": "BOT_PASTE_MASK", "GKO": "OUTLINE",
}
DRILLS = {"PTH_Through": "PLATED", "PTH_Through_Via": "PLATED", "NPTH_Through": "NON_PLATED"}
# 此宏的四个圆盘、四边和中心多边形恰是矩形与半径 $1/2 的圆的 Minkowski 和。
ROUNDRECT = (
    "%AMRoundRect*1,1,$1,$2,$3*1,1,$1,$4,$5*1,1,$1,0-$2,0-$3*1,1,$1,0-$4,0-$5*"
    "20,1,$1,$2,$3,$4,$5,0*20,1,$1,$4,$5,0-$2,0-$3,0*20,1,$1,0-$2,0-$3,0-$4,0-$5,0*"
    "20,1,$1,0-$4,0-$5,$2,$3,0*4,1,4,$2,$3,$4,$5,0-$2,0-$3,0-$4,0-$5,$2,$3,0*%"
)


def need(ok, reason):
    if not ok:
        raise ValueError(reason)


def digest(data):
    return sha256(data).hexdigest()


def rounded(core, r):
    if not r:
        return core
    need(math.isfinite(r) and 0 < r < 100, "非法半径")
    n = max(12, math.ceil(math.pi / 4 / math.acos(1 - min(SAG / r, 1))))
    return core.buffer(r, quad_segs=n)


def stadium(x, y, w, h):
    dx, dy = max(w-h, 0)/2, max(h-w, 0)/2
    axis = LineString([(x-dx, y-dy), (x+dx, y+dy)]) if dx or dy else Point(x, y)
    return axis, min(w, h) / 2


@dataclass
class Op:
    kind: str
    dark: bool
    line: int
    core: object
    radius: float
    category: str

    def __post_init__(self):
        self.geo = rounded(self.core, self.radius)
        need(self.geo.is_valid and self.geo.area > 0, f"图元无效 L{self.line}")

    @property
    def xywh(self):
        x0, y0, x1, y1 = self.core.bounds
        return [(x0+x1)/2, (y0+y1)/2, x1-x0+2*self.radius, y1-y0+2*self.radius]

    def gap(self, other):
        return self.core.distance(other.core)-self.radius-other.radius

    def data(self):
        return {"line": self.line, "kind": self.kind, "xywh": self.xywh, "r": self.radius}


def flash(x, y, kind, args):
    if kind == "C":
        return Point(x, y), args[0]/2
    if kind == "O":
        return stadium(x, y, *args)
    if kind == "R":
        w, h = args
        return box(x-w/2, y-h/2, x+w/2, y+h/2), 0
    d, u, v, a, b = args
    need(u*v != 0 and ((a, b) == (-u, v) or (a, b) == (u, -v)), "圆角矩形非正交")
    return box(x-abs(u), y-abs(v), x+abs(u), y+abs(v)), d/2


class Plot:
    def __init__(self, ops):
        self.ops = ops
        self.flashes = [o for o in ops if o.kind in ("C", "R", "O", "RoundRect") and o.dark]
        self.strokes = [o for o in ops if o.kind == "line" and o.dark]
        self.image = GeometryCollection()
        for dark, batch in groupby(ops, key=lambda o: o.dark):
            region = union_all([o.geo for o in batch])
            self.image = self.image.union(region) if dark else self.image.difference(region)
        need(self.image.is_valid, "图像拓扑无效")

    def summary(self):
        return {"area": self.image.area, "flashes": len(self.flashes),
                "strokes": len(self.strokes), "regions": sum(o.kind == "region" for o in self.ops),
                "clear": sum(not o.dark for o in self.ops)}


def gerber(data, label):
    """明确拒绝不支持的绘图指令，不能仅靠提取坐标重建。"""
    lines = [(i, s.strip()) for i, s in enumerate(data.decode("utf-8-sig").splitlines(), 1) if s.strip()]
    need(lines and lines[0][1] == f"G04 Layer: {label}*" and lines[-1][1] == "M02*",
         f"{label} 层名或终止符不符")
    aps, ops = {}, []
    cur = aperture = rings = None
    dark = True
    flags = set()
    category = ""
    for line, s in lines[:-1]:
        msg = f"{label} L{line} {s[:100]}"
        if s.startswith("G04 ") and s.count("*") == 1 and s.endswith("*"):
            if s.endswith(" Start*"):
                category = s[4:-7]
            elif s.endswith(" End*"):
                category = ""
            continue
        if s in ("%FSLAX45Y45*%", "%MOMM*%", ROUNDRECT, "G75*"):
            need(s not in flags and not ops, msg)
            flags.add(s)
            continue
        if s in ("%LPD*%", "%LPC*%"):
            need(rings is None, msg)
            dark = s == "%LPD*%"
            continue
        if m := re.fullmatch(r"%ADD(\d+)(C|R|O|RoundRect),([0-9X.\-]+)\*%", s):
            index, kind, values = m.groups()
            params = tuple(map(float, values.split("X")))
            need(int(index) >= 10 and index not in aps and
                 len(params) == {"C": 1, "R": 2, "O": 2, "RoundRect": 5}[kind], msg)
            need(all(math.isfinite(d) and abs(d) < 100 for d in params), msg)
            need((min(params) > 0 if kind != "RoundRect" else params[0] > 0 and ROUNDRECT in flags), msg)
            aps[index] = kind, params
            continue
        need({"%FSLAX45Y45*%", "%MOMM*%"} <= flags, msg)
        if m := re.fullmatch(r"(?:G54)?D(\d+)\*", s):
            need(m[1] in aps and rings is None, msg)
            aperture = aps[m[1]]
            continue
        if s == "G36*":
            need(rings is None, msg)
            rings = []
            continue
        if s == "G37*":
            need(rings, msg)
            region = GeometryCollection()
            for ring in rings:
                need(len(ring) >= 4 and ring[0] == ring[-1], msg)
                shape = Polygon(ring)
                need(shape.is_valid and not region.boundary.crosses(shape.boundary) if
                     not region.is_empty else shape.is_valid, msg)
                region = region.symmetric_difference(shape)
            ops.append(Op("region", dark, line, region, 0, category))
            rings = None
            cur = None
            continue
        m = re.fullmatch(r"G01X(-?\d{1,9})Y(-?\d{1,9})D0([123])\*", s)
        need(m is not None, msg)
        xy = (int(m[1])/100000, int(m[2])/100000)
        if rings is not None:
            if m[3] == "2":
                rings.append([xy])
            else:
                need(m[3] == "1" and rings, msg)
                rings[-1].append(xy)
        elif m[3] == "1":
            need(cur is not None and xy != cur and aperture and aperture[0] == "C", msg)
            ops.append(Op("line", dark, line, LineString([cur, xy]), aperture[1][0]/2, category))
        elif m[3] == "3":
            need(aperture, msg)
            core, radius = flash(*xy, *aperture)
            ops.append(Op(aperture[0], dark, line, core, radius, category))
        cur = xy
    need(rings is None and {"%FSLAX45Y45*%", "%MOMM*%"} <= flags, f"{label} 头部或区域不完整")
    return Plot(ops)


def drills(data, layer):
    lines = [(i, s.strip()) for i, s in enumerate(data.decode("utf-8-sig").splitlines(), 1) if s.strip()]
    need([s for _, s in lines[:2]] == [f";TYPE={DRILLS[layer]}", f";Layer: {layer}"], f"{layer} 镀性或层名")
    commands = [(i, s) for i, s in lines if not s.startswith(";")]
    need([s for _, s in commands[:2]] == ["M48", "METRIC,LZ,0000.00000"]
         and commands[-1][1] == "M30", f"{layer} 钻孔格式")
    tools, ops, flags = {}, [], []
    tool = None
    for line, s in commands[2:-1]:
        msg = f"{layer} L{line} {s[:100]}"
        if m := re.fullmatch(r"T(\d+)C(\d+\.\d{1,5})", s):
            need(not flags and m[1] not in tools and 0 < float(m[2]) < 60, msg)
            tools[m[1]] = float(m[2])/2
        elif s in ("%", "G05", "G90"):
            flags.append(s)
        elif m := re.fullmatch(r"T(\d+)", s):
            need(m[1] in tools and flags == ["%", "G05", "G90"], msg)
            tool = tools[m[1]]
        else:
            need(tool and flags == ["%", "G05", "G90"], msg)
            ends = []
            for hole in s.split("G85"):
                m = re.fullmatch(r"X(-?\d+\.\d{1,5})Y(-?\d+\.\d{1,5})", hole)
                need(m, msg)
                ends.append((float(m[1]), float(m[2])))
            need(len(ends) == 1 or (len(ends) == 2 and ends[0] != ends[1]), msg)
            axis = Point(ends[0]) if len(ends) == 1 else LineString(ends)
            ops.append(Op("G85" if len(ends) > 1 else "round", True, line, axis, tool, layer))
    need(flags == ["%", "G05", "G90"], f"{layer} 缺绝对坐标声明")
    return ops


def unpack(data):
    plots, tables, inventory = {}, {}, {}
    with ZipFile(BytesIO(data)) as archive:
        names = archive.namelist()
        need(len(names) == len(set(k.casefold() for k in names)), "制造包重名")
        need(sum(z.file_size for z in archive.infolist()) <= 40_000_000, "制造包超出本例范围")
        for name in names:
            need("/" not in name and "\\" not in name, "制造包应扁平")
            raw = archive.read(name)
            ext = name.rsplit(".", 1)[-1]
            if ext in LAYERS:
                need(ext not in plots and name.startswith("Gerber_"), name)
                plots[ext] = gerber(raw, LAYERS[ext])
            elif ext == "DRL":
                key = name.removeprefix("Drill_").removesuffix(".DRL")
                need(key in DRILLS and name == f"Drill_{key}.DRL" and key not in tables, name)
                tables[key] = drills(raw, key)
            else:
                need(name in ("FlyingProbeTesting.json", "PCB下单必读.txt", "Gerber_DrillDrawingLayer.GDD"),
                     f"未核图层或附档 {name}")
            inventory[name] = digest(raw)
    need(set(LAYERS)-{"GBP"} <= plots.keys(), "缺少制造图层")
    plots.setdefault("GBP", Plot([]))
    return plots, tables, inventory
