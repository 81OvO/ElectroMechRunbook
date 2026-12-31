"""Discover evidence without a board-specific manifest. All dimensions in mm."""
from collections import defaultdict
import csv
from hashlib import sha256
import io
import json
import math
from pathlib import Path, PurePosixPath
import re
from zipfile import ZipFile

from .plots import role, gerber, excellon, require


def members(path):
    """Read in memory. Reject duplicate paths, links and ambiguous archives."""
    count = size = 0
    def reserve(n):
        nonlocal count, size
        count += 1
        size += n
        require(count <= 4096 and size <= 256 * 1024**2, "package limit")
    def archive(source, level):
        require(level <= 1, "nested ZIP depth")
        seen = set()
        with ZipFile(source) as z:
            for e in z.infolist():
                name = e.filename.replace("\\", "/")
                key = PurePosixPath(name)
                require(not key.is_absolute() and ".." not in key.parts and ":" not in name
                        and str(key).casefold() not in seen and (e.external_attr >> 28) != 10
                        and not e.flag_bits & 1, "unsafe or ambiguous ZIP")
                seen.add(str(key).casefold())
                if not e.is_dir():
                    reserve(e.file_size)
                    data = z.read(e)
                    if name.lower().endswith(".zip"):
                        yield from archive(io.BytesIO(data), level+1)
                    else:
                        yield key.name, data
    if path.is_file() and path.suffix.lower() == ".eprj3":
        path = path.parent
    if path.is_dir():
        for item in sorted(path.rglob("*")):
            require(not item.is_symlink() and not getattr(item, "is_junction", lambda: False)(), "link")
            if item.is_file():
                reserve(item.stat().st_size)
                if item.suffix.lower() == ".zip":
                    yield from archive(item, 1)
                else:
                    yield item.name, item.read_bytes()
    elif path.suffix.lower() == ".epcb2":
        yield path.name, path.read_bytes()
    else:
        yield from archive(path, 0)


def _unique(pairs):
    d = {}
    for k, v in pairs:
        require(k not in d, "duplicate key " + str(k))
        d[k] = v
    return d


def parse(text):
    return json.loads(text, object_pairs_hook=_unique)


def number(v):
    require(type(v) in (int, float, str) and math.isfinite(float(v)), "expected finite number")
    return float(v)


def mm(field):
    s = field.lower().strip()
    return number(s[:-3])*.0254 if s.endswith("mil") else number(s.removesuffix("mm"))


def side(field):
    v = field.lower().strip()
    if v in ("top", "t", "toplayer", "1", "f.cu", "顶层"):
        return "T"
    if v in ("bottom", "bot", "b", "bottomlayer", "2", "b.cu", "底层"):
        return "B"
    require(v in ("through", "both", "multi", "all"), "unknown side")
    return "*"


def mounted(value):
    value = value.strip().lower()
    require(value in ("1", "0", "yes", "no", "true", "false", "y", "n", "dnp", "是", "否"), "fit flag")
    return value in ("1", "yes", "true", "y", "是")


def tables(board, name, text):
    first = text.splitlines()[0]
    delim = max(("\t", ",", ";"), key=first.count)
    stream = csv.reader(io.StringIO(text), delimiter=delim, strict=True)
    keys = [re.sub(r"\s+|_", "", s.lower()) for s in next(stream)]
    def key(*aliases):
        return next((a for a in aliases if a in keys), None)
    ref = key("designator", "ref", "reference", "refdes", "位号")
    if not ref:
        return
    x, y = key("midx", "x", "centerx", "posx"), key("midy", "y", "centery", "posy")
    layer = key("side", "layer", "面", "层")
    pin = key("pin", "pad", "number")
    fit = key("dnp", "mounted", "fitted", "emrfitted", "addintobom", "populate")
    rot = key("rotation", "angle", "rot")
    if x and y and layer:
        if not pin and not rot and not re.search(r"(?i)place|pnp|cpl|贴片", name):
            return
        kind = "pads" if pin else "pnp"
    elif fit or key("footprint", "quantity", "qty", "value") or "bom" in name.lower():
        kind = "bom"
    else:
        return
    require(len(set(keys)) == len(keys), "duplicate columns")
    if kind in board.tables:
        other = Evidence()
        tables(other, name, text)
        if kind == "pnp":
            for r in board.pnp.keys() & other.pnp.keys():
                left, right = board.refs[r]["pnp"], other.refs[r]["pnp"]
                if "refx" in left and "refx" in right:
                    require(all(abs(mm(left[k])-mm(right[k])) <= .012 for k in ("refx","refy")),
                            "placement origins disagree")
            require(board.pnp.keys() == other.pnp.keys() and all(
                math.dist(value[0], other.pnp[r][0]) <= .012 and value[1:] == other.pnp[r][1:]
                for r, value in board.pnp.items()), "placement files disagree")
        else:
            require(kind == "bom" and board.bom == other.bom, "duplicate or conflicting tables")
        return
    board.tables.add(kind)
    for fields in stream:
        if not fields:
            continue
        row = dict(zip(keys, [v.strip() for v in fields], strict=True))
        r = row[ref]
        require(r, "empty reference")
        if kind == "bom":
            for part in re.split(r"[,;\s]+", r):
                require(part and part not in board.bom, "duplicate BOM ref " + part)
                board.bom[part] = (False if row[fit].lower() == "dnp" else mounted(row[fit]) != (fit == "dnp")) if fit else True
                board.refs[part]["bom"] = {k: v for k, v in row.items() if k != "no."}
        else:
            point, s = (mm(row[x]), mm(row[y])), side(row[layer])
            if pin:
                pad = r, row[pin]
                if row.get("type", "").upper() == "VIA":
                    board.vias.append((point, row["net"]))
                else:
                    board.pad(pad, point, s, row["net"])
            else:
                require(r not in board.pnp and s != "*", "invalid placement " + r)
                board.pnp[r] = point, s, number(row[rot]) if rot else None
                board.refs[r]["pnp"] = row


def nets(text):
    if text.lstrip().startswith("{"):
        for part in parse(text)["components"].values():
            for p in part["pinInfoMap"].values():
                if p["net"]:
                    yield (part["props"]["Designator"], str(p["number"])), p["net"]
    else:
        rows = [line.strip() for line in text.splitlines() if line.strip()]
        require(rows.count("(") == rows.count(")") > 0, "invalid netlist")
        net = None
        for row in rows:
            if row == "(":
                require(net is None, "nested netlist")
                net = ""
            elif row == ")":
                require(net, "empty net")
                net = None
            elif net == "":
                net = row
            elif net:
                r, sep, pin = row.split()[0].rpartition("-")
                require(sep and r and pin, "netlist pin")
                yield (r, pin), net
        require(net is None, "unclosed netlist")


def _mil(v):
    return round(number(v) * .0254, 7)


def native(board, text):
    docs = defaultdict(list)
    pcb = None
    doc = None
    for line in text.splitlines():
        if not line.strip():
            continue
        header, body = line.split("||", 1)
        head, obj = parse(header), parse(body.removesuffix("|") or "null")
        typ = head["type"]
        if typ == "DOCHEAD":
            doc = obj["docType"], obj["uuid"]
            if doc[0] == "PCB":
                require(pcb is None, "multiple PCB documents")
                pcb = doc
        else:
            require(doc, "missing DOCHEAD")
            docs[doc].append((typ, head.get("id"), obj))
    require(pcb and not board.native and docs[pcb], "missing or ambiguous PCB")
    board.native = pcb[1]
    # Journal entries replace earlier revisions. Empty bodies delete the object.
    for key, log in docs.items():
        current = {}
        for t, i, v in log:
            if v is None:
                current.pop((t, i), None)
            else:
                current[t, i] = (t, i, v)
        docs[key] = list(current.values())
    rows = docs[pcb]
    attrs = defaultdict(dict)
    links = defaultdict(dict)
    layers = [1]
    for typ, uid, v in rows:
        if typ == "ATTR":
            attrs[v["parentId"]][v["key"]] = v["value"]
        elif typ == "PAD_NET":
            _, part, pin, *_ = parse(uid)
            links[part][str(pin)] = v["padNet"]
        elif typ == "LAYER" and v["layerType"] in ("SIGNAL", "PLANE") and v.get("use", True):
            layers.append(v["layerId"])
    layers.append(2)
    board.stack = layers
    for typ, uid, v in rows:
        if typ == "COMPONENT":
            a = dict(attrs[uid])
            # Editor stores BOM overrides in COMPONENT.attrs as well as ATTR.
            for key in ("Add into BOM", "EMR_Fitted"):
                if key in v.get("attrs", {}):
                    actual = v["attrs"][key]
                    require(key not in a or a[key] == actual, "contradictory assembly attributes")
                    a[key] = actual
            r = a.get("Designator") or v.get("attrs", {}).get("Designator")
            require(r and r not in board.poses, "missing or duplicate component")
            s = side(str(v["layerId"]))
            x, y, angle = _mil(v["x"]), _mil(v["y"]), number(v.get("angle", 0))
            board.poses[r] = ((x, y), s, angle)
            board.refs[r]["native"] = (uid, v, a, links[uid])
            fp = docs["FOOTPRINT", a.get("Footprint")]
            for t, _, p in fp:
                if t != "PAD" or not p["num"]:
                    continue
                pin = str(p["num"])
                dx, dy = _mil(p["centerX"]), _mil(p["centerY"])
                if s == "B":
                    dy = -dy  # native bottom reflects Y before rotation
                c, sn = math.cos(math.radians(angle)), math.sin(math.radians(angle))
                point = (round(x+c*dx-sn*dy, 6), round(y+sn*dx+c*dy, 6))
                board.pad((r, pin), point, pad_side(p,s), links[uid].get(pin, ""))
            board.refs[r]["footprint"] = fp
        elif typ == "LINE" and v["layerId"] in layers:
            pts = [(_mil(v[k+"X"]), _mil(v[k+"Y"])) for k in ("start", "end")]
            board.track(uid, layers.index(v["layerId"])+1, pts, _mil(v["width"]), v.get("netName"), v)
        elif typ == "VIA":
            board.vias.append(((_mil(v["centerX"]), _mil(v["centerY"])), v["netName"]))
            board.other[uid] = v
        elif typ not in ("ATTR", "PAD_NET", "META", "CANVAS"):
            board.other[f"{typ}/{uid}"] = v
    require(board.poses or board.tracks, "empty PCB")


def pad_side(p, face):
    hole = p.get("hole")
    if hole is None:
        return face
    require(type(hole) is dict and all(type(hole.get(k)) in (int,float)
            for k in ("width","height")), "invalid native hole geometry")
    # Some SMD libraries store an empty drill as a zero-diameter circle.
    if (type(p.get("layerId")) is int and p["layerId"] in (1, 2)
            and hole.get("holeType") == "ROUND" and hole["width"] == hole["height"] == 0):
        return face
    require(min(hole["width"],hole["height"]) > 0, "invalid native drill dimensions")
    return "*"


class Evidence:
    def __init__(self):
        self.plots, self.bom, self.pnp, self.poses = {}, {}, {}, {}
        self.refs = defaultdict(dict)
        self.tracks, self.other, self.pads, self.expected = {}, {}, {}, {}
        self.tables = set()
        self.issues, self.vias, self.holes, self.stack = [], [], [], []
        self.native = self.index = None
        self.positions = {}
        self.depth = 0
        self.drilled = False
        self.drill_unknown = False
        self.sources = {}

    def issue(self, code, unknown=False, **detail):
        self.issues.append(dict(code=code, status="unknown" if unknown else "fail", **detail))

    def pad(self, key, point, s, net):
        require(all(key), "pad identity")
        if key in self.pads:
            old, face, name = self.pads[key]
            if math.dist(old, point) > .002 or face != s or name and net and net != name:
                self.issue("PAD_CONFLICT", ref=key[0], pin=key[1])
            net = name or net
        self.pads[key] = point, s, net

    def track(self, uid, layer, points, width, net, raw=None):
        require(uid and uid not in self.tracks and width > 0, "invalid track")
        self.tracks[uid] = dict(layer=layer, points=points, width=width, net=net, source=raw)

    def read(self, name, text):
        low = name.lower()
        if low.endswith(".epcb2"):
            native(self, text)
        elif low.endswith(".eprj3"):
            require(not self.index, "multiple projects")
            self.index = parse(text)
        elif low == "flyingprobetesting.json":
            probe = parse(text)
            require(probe["lengthUnit"].lower() in ("mil", "mm"), "probe units")
            scale = _mil if probe["lengthUnit"].lower() == "mil" else number
            table = probe["pins"]
            for row in table["rows"]:
                fields = dict(zip(table["fields"], row, strict=True))
                r, _, pin = fields["PIN_NAME"].rpartition("_")
                xy = scale(fields["PIN_X"]), scale(fields["PIN_Y"])
                self.pad((r, pin), xy, side(fields["LAYER"]) if fields["PIN_TYPE"] == "SMD" else "*",
                         fields["NET_NAME"])
        elif low.endswith((".csv", ".tsv")):
            tables(self, name, text)
        elif low.endswith(".net"):
            data = _unique(nets(text))
            require(data and (not self.expected or self.expected == data), "netlist mismatch")
            self.expected = data
        elif "M48" in text or "%FS" in text or low.endswith((".drl", ".gbr", ".xln", ".ger")):
            tag = role(name, text)
            if tag in ("PTH", "NPTH", "drill"):
                holes = list(excellon(text, tag == "PTH"))
                if tag == "drill" and holes:
                    self.drill_unknown = True
                    self.issue("PLATING_UNKNOWN", True, file=name)
                self.drilled |= tag == "PTH" or not holes and tag == "drill"
                self.holes.extend(holes)
            elif tag:
                require(tag not in self.plots, "ambiguous plot " + tag)
                self.plots[tag] = gerber(text)
                if tag.startswith("L"):
                    if match := re.search(r"(?i)TF\.FileFunction,Copper,L\d+,(Top|Inr|Bot)", text):
                        self.positions[int(tag[1:])] = match[1].lower()
            elif not low.endswith((".gdd", ".gda", ".gd1", ".gd2")) and not (
                    low.endswith(".gdl") and text.startswith("G04 Layer: DocumentLayer*")):
                self.issue("LAYER_UNKNOWN", True, file=name)
        else:
            return
        self.sources[name] = sha256(text.encode()).hexdigest()

    def resolve(self):
        plots = self.plots
        if self.index and (not self.native or self.native not in self.index.get("profile", {}).get("pcbs", {})):
            self.issue("PROJECT_INDEX", True)
        if "T" in plots:
            require("L1" not in plots, "duplicate top")
            plots["L1"] = plots.pop("T")
        top = max([int(k[1:]) for k in plots if k.startswith("L")] or [0])
        if "B" in plots:
            top += 1
            plots["L"+str(top)] = plots.pop("B")
        require(top <= 256, "stack limit")
        self.depth = top
        for i, label in self.positions.items():
            if label != ("top" if i == 1 else "bot" if i == top else "inr"):
                self.issue("STACK_MISMATCH", True, layer=i)
        if self.stack and top and len(self.stack) != top:
            self.issue("STACK_MISMATCH", True)
        for k, plot in plots.items():
            if k.startswith("L"):
                layer = int(k[1:])
                for i, (points, width, net) in enumerate(plot.lines):
                    self.track(f"{k}:{i+1}", layer, points, width, net)
                for point, _, attrs in plot.flashes:
                    if "P" in attrs:
                        ref, pin, *_ = attrs["P"].split(",")
                        s = "T" if layer == 1 else "B" if layer == top else "*"
                        self.pad((ref, pin), point, s, attrs.get("N"))
            self.other[k] = sha256(plot.image.normalize().wkb).hexdigest()
        for key, (point, s, name) in list(self.pads.items()):
            net = self.expected.get(key)
            if (self.expected and not net and "native" in self.refs[key[0]]
                    and self.refs[key[0]]["native"][3].get(key[1]) == ""):
                name = ""
            if self.expected and name and net != name:
                self.issue("NET_MISMATCH", ref=key[0], pin=key[1])
            if not (net or name) and not self.native:
                self.issue("NET_UNKNOWN", True, ref=key[0], pin=key[1])
            self.pads[key] = point, s, net or name or ("isolated/" + ".".join(key))
            self.refs[key[0]].setdefault("pads", {})[key[1]] = self.pads[key]
        for r, p in self.expected.keys() - self.pads.keys():
            self.issue("PAD_UNKNOWN", True, ref=r, pin=p)
        if self.holes:
            self.other["drill"] = sorted(set(self.holes))
            self.holes = self.other["drill"]
        for point, net in self.vias:
            self.other[f"via/{point}"] = net


def discover(path):
    b = Evidence()
    for name, raw in members(Path(path)):
        try:
            try:
                text = raw.decode("utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig")
            except UnicodeDecodeError:
                text = raw.decode("gb18030")
            b.read(name, text)
        except (ValueError, KeyError, IndexError, TypeError, AttributeError, ArithmeticError, csv.Error) as exc:
            if name.lower().endswith((".drl", ".xln", ".exc", ".ncd", ".tap")) or b"M48" in raw:
                b.drill_unknown = True
            if not isinstance(exc, UnicodeError) or b"M48" in raw or name.lower().endswith((".net", ".csv", ".gbr", ".epcb2", ".drl", ".xln")):
                b.issue("READ_ERROR", True, file=name, reason=str(exc)[:100])
    b.resolve()
    return b

