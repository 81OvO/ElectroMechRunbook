"""Offline RS-274X/X2 and Excellon readers. Never add nominal copper."""
from dataclasses import dataclass, field
import math
from pathlib import PurePosixPath
import re

import shapely as sh
from shapely.affinity import translate
from .metal.decode import _aperture, _stroke


def require(condition, message):
    if not condition:
        raise ValueError(message)


def _plating(name, data):
    """Require a whole hole-class token or an explicit Excellon header field."""
    classes = set()

    def classify(value):
        key = re.sub(r"[\s._-]", "", value.upper())
        if key in ("PTH", "PLATED"):
            classes.add("PTH")
        elif key in ("NPTH", "NONPLATED", "UNPLATED", "NOTPLATED"):
            classes.add("NPTH")
        else:
            classes.add("drill")

    # Never infer plating from the word VIA, prose or a project-name substring.
    stem = PurePosixPath(name).stem
    for token in re.findall(r"(?i)(?<![^\W_])(?:NPTH|PTH|(?:NON|NOT|UN)[ ._-]*PLATED|PLATED)(?![^\W_])", stem):
        classify(token)
    for raw in data.splitlines():
        line = raw.strip().upper()
        if line in ("%", "M95"):
            break
        if m := re.fullmatch(r";\s*TYPE\s*=\s*(.*)", line):
            classify(m[1])
        elif m := re.fullmatch(r";\s*LAYER:\s*(NPTH|PTH)(?:_THROUGH(?:_VIA)?)?", line):
            classify(m[1])
        elif m := re.fullmatch(r";\s*(?:#@!\s*)?TF\.FILEFUNCTION,([^,]+)(?:,(.*))?", line):
            classify(m[1])
            for field in (m[2] or "").split(","):
                if field.strip() in ("PTH", "NPTH", "BLIND", "BURIED"):
                    classify(field)
    return classes.pop() if len(classes) == 1 else "drill"


def role(name, data):
    """Return physical role, including X2 stack indices when present."""
    low = name.lower()
    ext = PurePosixPath(low).suffix[1:]
    if re.search(r"(?m)^M48\s*$", data):
        return _plating(low, data)
    x2 = re.search(r"(?i)TF\.FileFunction,([^*]+)", data)
    if x2:
        fields = x2[1].lower().split(",")
        if fields[0] == "profile":
            return "edge"
        if fields[0] == "copper":
            require(re.fullmatch(r"l[1-9]\d*", fields[1]), "X2 copper layer")
            return "L" + fields[1][1:]
        for prefix, label in (("legend", "silk"), ("soldermask", "mask"), ("paste", "paste")):
            if fields[0] == prefix:
                require(fields[1] in ("top", "bot", "bottom"), "X2 side")
                return label + ("T" if fields[1] == "top" else "B")
    table = dict(gtl="T", gbl="B", gts="maskT", gbs="maskB", gtp="pasteT", gbp="pasteB",
                 gto="silkT", gbo="silkB", gko="edge", gm1="edge", gml="edge", dim="edge",
                 cmp="T", sol="B", stc="maskT", sts="maskB", plc="silkT", pls="silkB")
    if ext in table:
        return table[ext]
    header = re.search(r"(?i)G04\s+Layer:\s*([^*]+)", data)
    label = re.sub(r"[^a-z0-9]", "", (header[1].lower() if header else PurePosixPath(low).stem))
    if any(s in label for s in ("outline", "edgecuts", "profile", "boardshape")):
        return "edge"
    if m := re.search(r"innerlayer(\d+)", label):
        return "L" + str(int(m[1])+1)
    inner = re.fullmatch(r"g(?:l)?(\d+)", ext) or re.search(r"(?:layer|cu|l)(\d+)$", label)
    if inner:
        return "L" + inner[1]
    inner = re.search(r"(?:inner|in)(\d+)", label)
    if inner:
        return "L" + str(int(inner[1]) + 1)
    for side, aliases in (("T", ("top", "front")), ("B", ("bot", "back"))):
        for kind, variants in (("paste", ("paste", "stencil", "cream")), ("silk", ("silk", "legend")),
                               ("mask", ("mask", "solder")), ("", ("cu", "copper"))):
            if any(s in label for s in variants) and (any(a in label for a in aliases)
                    or any(label.endswith(("f" if side == "T" else "b") + v) for v in variants)):
                return kind + side
        if any(a in label for a in aliases):
            return side
    return None


@dataclass
class Plot:
    image: object = None
    lines: list = field(default_factory=list)
    flashes: list = field(default_factory=list)
    regions: list = field(default_factory=list)


def _coords(raw, fmt, unit, pad_right):
    if "." in raw:
        return float(raw) * unit
    digits = raw.lstrip("+-")
    require(len(digits) <= sum(fmt), "coordinate overflow")
    if pad_right:
        digits = digits.ljust(sum(fmt), "0")
    return (-1 if raw.startswith("-") else 1) * int(digits) * unit / 10**fmt[1]


def _arc(start, end, delta, clockwise):
    origin = (start[0]+delta[0], start[1]+delta[1])
    radius = math.dist(origin, start)
    require(radius > 0 and abs(math.dist(origin, end)-radius) < .002, "arc radius")
    angles = [math.atan2(y-origin[1], x-origin[0]) for x, y in [start, end]]
    sign = -1 if clockwise else 1
    sweep = sign * (((angles[1]-angles[0])*sign) % math.tau or math.tau)
    n = max(2, math.ceil(abs(sweep) * math.sqrt(radius / .0008)))
    require(n <= 50000, "arc too large")
    return [start] + [(origin[0]+radius*math.cos(angles[0]+sweep*i/n),
                       origin[1]+radius*math.sin(angles[0]+sweep*i/n)) for i in range(1, n)] + [end]


def gerber(text):
    plot = Plot()
    macros, tools, attrs = {}, {}, {}
    def macro(m):
        macros[m[1]] = "".join(m[2].split()).rstrip("*")
        return ""
    text = re.sub(r"%AM([^*]+)\*([^%]+)%", macro, text)
    tokens = [t.strip(" \t\r\n%") for t in text.split("*") if t.strip(" \t\r\n%")]
    require(tokens and tokens[-1] in ("M02", "M2"), "Gerber M02")
    pos = selected = op = unit = fmt = None
    dark = True
    multi = False
    mode = 1
    region = None
    batches = []
    def add(shape):
        if not batches or batches[-1][0] != dark:
            batches.append((dark, []))
        batches[-1][1].append(shape)
    for token in tokens[:-1]:
        t = token.removeprefix("G04 #@! ")
        if t.startswith(("G04", "G4 ", "TA.", "TF.", "IN", "LN")):
            if t.lower().startswith("tf.filepolarity,negative"):
                raise ValueError("negative file")
            continue
        if t.startswith("TO."):
            key, _, value = t.partition(",")
            attrs[key[3:]] = value
            continue
        if t.startswith("TD"):
            if t == "TD":
                attrs.clear()
            else:
                attrs.pop(t[2:].lstrip("."), None)
            continue
        if t in ("LPD", "LPC"):
            require(region is None, "polarity inside region")
            dark = t == "LPD"
            continue
        if t in ("MOMM", "MOIN", "G70", "G71"):
            require(unit is None, "duplicate units")
            unit = 1 if t in ("MOMM", "G71") else 25.4
            continue
        if m := re.fullmatch(r"FS([LT]?)AX(\d)(\d)Y\2\3", t):
            require(fmt is None, "duplicate format")
            fmt, pad = (int(m[2]), int(m[3])), m[1] == "T"
            continue
        if m := re.fullmatch(r"ADD(\d+)([^,]+)(?:,(.+))?", t):
            require(unit and int(m[1]) not in tools, "Gerber tool definition")
            values = [float(v) for v in m[3].split("X")] if m[3] else []
            if m[2] == "P":
                d, n, *rotation = values
                require(3 <= n <= 12 and n == int(n) and d > 0 and len(rotation) <= 1, "polygon")
                a = math.radians(rotation[0] if rotation else 0)
                shape = sh.Polygon([(unit*d/2*math.cos(a+i*math.tau/n),
                                     unit*d/2*math.sin(a+i*math.tau/n)) for i in range(int(n))])
            else:
                shape = _aperture(m[2], [v*unit for v in values], macros)
            tools[int(m[1])] = (shape, values[0]*unit if m[2] == "C" else None)
            continue
        if t in ("G90", "IPPOS", "ASAXBY", "LMN", "LR0", "LS1"):
            continue
        if t in ("G75", "G74"):
            multi = t == "G75"
            continue
        if t == "G36":
            require(region is None, "nested G36")
            region = []
            continue
        if t == "G37":
            require(region, "empty G36")
            shape = sh.Polygon()
            for ring in region:
                polygon = sh.Polygon(ring)
                if not polygon.is_valid:
                    area = polygon.area
                    polygon = sh.make_valid(polygon)
                    polygon = sh.union_all([g for g in sh.get_parts(polygon) if g.geom_type.endswith("Polygon")])
                    require(abs(area-polygon.area) < 1e-7, "ambiguous crossing")
                require(polygon.is_valid and polygon.area > 0, "invalid contour")
                shape = shape.symmetric_difference(polygon)
            add(shape)
            if dark:
                plot.regions.append(shape)
            region = None
            continue
        if m := re.fullmatch(r"(?:G54)?D(\d+)", t):
            if int(m[1]) >= 10:
                selected = tools[int(m[1])]
                continue
        if m := re.match(r"G0?([123])(?=[XYIJD]|$)", t):
            mode, t = int(m[1]), t[m.end():]
            if not t:
                continue
        m = re.fullmatch(r"((?:[XYIJ][+-]?\d+)*)(?:D0?([123]))?", t)
        require(m and fmt and unit, "unsupported Gerber operation " + t[:40])
        pairs = re.findall(r"([XYIJ])([+-]?\d+)", m[1])
        require(len(dict(pairs)) == len(pairs), "duplicate axis")
        params = {a: _coords(v, fmt, unit, pad) for a, v in pairs}
        end = tuple(params.get(a, pos[i] if pos else None) for i, a in enumerate("XY"))
        op = int(m[2]) if m[2] else op
        require(None not in end and op, "missing point")
        if op == 2:
            if region is not None:
                region.append([end])
        elif op == 3:
            require(selected and region is None, "missing flash aperture")
            shape = translate(selected[0], *end)
            add(shape)
            if dark:
                plot.flashes.append((end, shape, attrs.copy()))
        else:
            require(pos and (mode == 1 or multi), "missing start or unsupported G74 arc")
            points = ([pos, end] if mode == 1 else
                      _arc(pos, end, (params.get("I", 0), params.get("J", 0)), mode == 2))
            if region is not None:
                require(region, "missing region start")
                region[-1].extend(points[1:])
            else:
                require(selected and selected[1], "noncircular stroke")
                shape = sh.union_all([_stroke(a, b, selected[1]) for a, b in zip(points, points[1:])])
                add(shape)
                if dark:
                    plot.lines.append((points, selected[1], attrs.get("N")))
        pos = end
    require(unit and fmt and region is None, "incomplete Gerber")
    image = sh.Polygon()
    for positive, batch in batches:
        shapes = sh.union_all(batch)
        image = image.union(shapes) if positive else image.difference(shapes)
    plot.image = image
    return plot


def excellon(text, plated):
    rows = [line.split(";")[0].strip().upper() for line in text.splitlines()]
    rows = [row for row in rows if row]
    require(rows[0] == "M48" and rows[-1] in ("M30", "M00"), "Excellon header/trailer")
    fmt = unit = diameter = last = None
    tools = {}
    header = re.search(r"(?i)FILE_FORMAT\s*=\s*(\d):(\d)", text)
    if header:
        fmt = int(header[1]), int(header[2])
    for row in rows[1:-1]:
        if row in ("%", "M95", "G05", "G90", "T0", "T00", "FMAT,2", "ICI,OFF"):
            continue
        if m := re.fullmatch(r"(METRIC|INCH|M71|M72)(?:,(LZ|TZ))?(?:,(0+)\.(0+))?", row):
            unit = 1 if m[1] in ("METRIC", "M71") else 25.4
            pad = m[2] == "LZ"
            if m[3]:
                fmt = len(m[3]), len(m[4])
            continue
        if m := re.fullmatch(r"T(\d+)(?:F\d+)?(?:S\d+)?C([\d.]+)(?:F\d+)?(?:S\d+)?", row):
            require(unit and 0 < float(m[2]) < 1000 and int(m[1]) not in tools, "drill tool")
            tools[int(m[1])] = float(m[2])*unit
            continue
        if m := re.fullmatch(r"T(\d+)", row):
            diameter = tools[int(m[1])]
            continue
        require(diameter, "missing drill tool")
        points = []
        for point in row.split("G85"):
            m = re.fullmatch(r"(?:X([+-]?[\d.]+))?(?:Y([+-]?[\d.]+))?", point)
            require(m and point and len(points) < 2, "unsupported drill operation")
            require(all(not v or "." in v or fmt for v in m.groups()), "drill format missing")
            last = tuple(_coords(v, fmt, unit, pad) if v else last[i] for i, v in enumerate(m.groups()))
            points.append(last)
        yield points[0], points[-1], diameter, plated
    require(unit, "missing drill units")

