"""Offline pin/network checks. No board geometry, netlist generation or release."""

from collections import defaultdict
import math
import re

from circuit_io import load, need


ERRORS = frozenset("""
    NETLIST_DUPLICATE BOM_DUPLICATE BOM_EXTRA BOM_MISSING DNP_MISMATCH
    FOOTPRINT_MISMATCH VALUE_MISMATCH VALUE_INVALID RATING_MISMATCH UNDERVOLTAGE
    POWER_SHORT NO_PINS NC_CONNECTED FLOATING_NET IC_POWER IC_GROUND DECOUPLING_MISSING
""".split())
WARNINGS = frozenset("""
    FOOTPRINT_UNKNOWN VALUE_UNKNOWN NO_FITTED UNMARKED_PIN PULL_MISSING
    PIN_ROLES_UNKNOWN DECOUPLING_FAR DISTANCE_UNKNOWN ESD_MISSING FUSE_MISSING LED_LIMIT_MISSING
""".split())


def _ground(name):
    return bool(re.fullmatch(r"(?:[ADPES]?GND|VSS|VSSA|VSSD|0V|0)(?:[_-]\w+|\d+)?", name, re.I))


def _volts(name):
    s = name.upper().lstrip("+")
    m = re.fullmatch(r"(\d+)[V.](\d*)V?(?:_\w+)?", s) or re.fullmatch(r"V(\d+)P(\d+)", s)
    if m:
        return float(m[1] + "." + m[2])
    if s in {"V33", "V18"}:
        return int(s[1:]) / 10
    if re.fullmatch(r"V\d{1,2}F?", s):
        return int(s[1:].rstrip("F"))
    return None


def _power(name):
    return bool(_volts(name) or re.fullmatch(
        r"(?:[ADN]?VCC|[AD]?VDD|VDDA|VDDD|VBUS|VBAT|VIN|VOUT|VIO|VCCIO|VDDIO|VSYS|VREG|V\+)(?:[_-]\w+|\d+)?", name, re.I))


def _kind(part):
    ref = part.ref
    text = part.description.upper()
    if re.match(r"^(?:J|JP|P|CN|CON|USB|PORT|X)\d", ref) or re.search(r"\b(?:USB|EXTERNAL PORT|CONNECTOR)\b", text) and not re.match(r"^(?:U|IC|D|TVS|ESD|R|C)\d", ref):
        return "port"
    if re.match(r"^(?:ESD|TVS|ZD)\d", ref) or re.search(r"ESD|TVS|CLAMP|SMAJ|SMBJ|TPD\d|钳位", text):
        return "clamp"
    if re.match(r"^(?:LED|HL|LD)\d", ref) or (ref.startswith("D") and re.search(r"LED|\b(?:RED|GREEN|BLUE|YELLOW)\b", text)):
        return "led"
    if re.match(r"^(?:U|IC|MCU|LDO|REG)\d", ref) or re.search(r"\b(?:MCU|LDO|BUFFER)\b", text):
        return "ic"
    if re.match(r"^(?:F|FU|PTC|FUSE)\d", ref) or re.search(r"\b(?:FUSE|PTC|EFUSE)\b", text):
        return "fuse"
    if re.match(r"^C\d", ref):
        return "cap"
    if re.match(r"^R\d", ref):
        return "res"
    return "other"


def _value(text, kind):
    # 4k7, 4.7 kOhm and 4700 compare equally. Preserve the m/M distinction.
    text = text.replace("µ", "u").replace("μ", "u")
    m = re.match(r"^\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+))\s*([pPnNuUmMkKRG]?)(\d*)([FfΩ]|[Oo][Hh][Mm]s?)?(?=\s|$|/)", text)
    if not m:
        return None
    number, unit, tail, suffix = m.groups()
    if tail and (not unit or "." in number):
        return None
    if suffix and (suffix.lower() == "f") != (kind == "cap"):
        return None
    scale = {"p": -12, "n": -9, "u": -6, "m": -3, "M": 6, "k": 3, "r": 0, "g": 9, "": 0}
    return float(number + ("." + tail if tail else "")) * 10 ** scale["M" if unit == "M" else unit.lower()]


def _ratings(part):
    result = [float(m) for m in re.findall(r"(?<![\d.])([+-]?\d+(?:\.\d+)?)\s*[vV](?:DC)?\b", part.value)]
    if part.voltage:
        match = re.fullmatch(r"([+-]?\d+(?:\.\d+)?)\s*[vV]?", part.voltage)
        need(match, "无法辨认耐压字段")
        result.append(float(match[1]))
    return result


class Review:
    def __init__(self, parts, bom, distance):
        self.issues = []
        self.parts = self.index(parts, "NETLIST_DUPLICATE")
        self.external = bom is not None
        self.bom = self.index(bom or [], "BOM_DUPLICATE")
        self.distance = distance
        self.network = defaultdict(list)
        self.rails, self.grounds = set(), set()
        self.live = []
        self.values = {}
        for part in self.parts.values():
            for pin in part.pins:
                if pin.net and not pin.nc:
                    self.network[pin.net].append((part, pin))
                    if _ground(pin.net):
                        self.grounds.add(pin.net)
                    if _power(pin.net):
                        self.rails.add(pin.net)
            if part.fitted and (part.ref not in self.bom or self.bom[part.ref].fitted):
                self.live.append(part)
                if _kind(part) in ("ic", "port"):
                    names = {p.name.upper() for p in part.pins}
                    regulator = (_kind(part) == "ic" and {"IN", "OUT"} <= names
                                 and not any(_power(n) for n in names)
                                 and any(_ground(n) or n == "G" for n in names))
                    for pin in part.pins:
                        if not pin.nc and pin.net:
                            if _power(pin.name) or (regulator and pin.name.upper() in ("IN", "OUT")):
                                self.rails.add(pin.net)
                            if _ground(pin.name) or (_kind(part) == "ic" and pin.name.upper() == "G"):
                                self.grounds.add(pin.net)

        # A short is an error, not evidence that the return path is a
        # second input or can serve as a pull-up.
        self.conflicts = self.rails & self.grounds
        live_refs = {p.ref for p in self.live}
        self.connected = {
            net: [(p, pin) for p, pin in pins if p.ref in live_refs
                  or (p.terminal and not self.bom.get(p.ref, p).explicit_dnp)]
            for net, pins in self.network.items()
        }

    def issue(self, code, message, ref="", net="", *, severity="error", **details):
        need(code in (ERRORS if severity == "error" else WARNINGS), "未定义的电路规则或分级")
        self.issues.append(dict(code=code, message=message, ref=ref, net=net, severity=severity, **details))

    def warn(self, *args, **kwargs):
        self.issue(*args, severity="warn", **kwargs)

    def index(self, items, code):
        result = {}
        for item in items:
            if item.ref in result:
                self.issue(code, "位号重复", item.ref)
            result[item.ref] = item
        return result

    def reconcile(self):
        for ref in sorted(self.parts.keys() | self.bom.keys()):
            part, row = self.parts.get(ref), self.bom.get(ref)
            if not part:
                self.issue("BOM_EXTRA", "网表无此位号", ref)
                continue
            if not row:
                if self.external and part.fitted:
                    self.issue("BOM_MISSING", "BOM 遗漏实装位号", ref)
            else:
                if part.fitted != row.fitted:
                    self.issue("DNP_MISMATCH", "实装标记不符", ref)
                if not part.footprint or not row.footprint:
                    self.warn("FOOTPRINT_UNKNOWN", "封装缺失，需人工核对", ref)
                elif part.footprint.casefold() != row.footprint.casefold():
                    self.issue("FOOTPRINT_MISMATCH", "封装不符", ref)
            kind = _kind(part)
            if kind not in ("cap", "res") or not part.fitted:
                continue
            a = _value(part.value, kind)
            b = _value(row.value, kind) if row else None
            self.values[ref] = a if a is not None else b
            if a is not None and b is not None and not math.isclose(a, b):
                self.issue("VALUE_MISMATCH", "网表与 BOM 标称值不符", ref)
            if any(x is not None and (not math.isfinite(x) or x < 0 or (kind == "cap" and x == 0)) for x in (a,b)):
                self.issue("VALUE_INVALID", "标称值异常", ref)
            if self.values[ref] is None or (row and row.value and b is None) or (part.value and a is None):
                self.warn("VALUE_UNKNOWN", "阻容标称值无法完整解析", ref)
            ratings = _ratings(part) + (_ratings(row) if row else [])
            if ratings:
                if len(set(ratings)) > 1:
                    self.issue("RATING_MISMATCH", "耐压标注不一致", ref)
                if part.nets & self.grounds:
                    for net in sorted(part.nets - self.grounds):
                        volts = _volts(net)
                        if volts and min(ratings) < volts:
                            self.issue("UNDERVOLTAGE", "标注耐压低于网络标称电压", ref, net,
                                       rated_v=min(ratings), rail_v=volts)
                if min(ratings) <= 0 or not all(map(math.isfinite, ratings)):
                    self.issue("VALUE_INVALID", "耐压标注异常", ref)

    def topology(self):
        for net in sorted(self.conflicts):
            self.issue("POWER_SHORT", "电源和地直接共网", net=net)
        if not self.live:
            self.warn("NO_FITTED", "没有可核的实装元件")
        for part in self.live:
            if not part.pins:
                self.issue("NO_PINS", "器件没有网络记录", part.ref)
            unmarked = [p.number for p in part.pins if not p.net and not p.nc]
            if unmarked:
                self.warn("UNMARKED_PIN", "空脚未见显式 NC，核实原理图", part.ref, pins=unmarked)
            for pin in part.pins:
                if pin.nc and pin.net and not re.fullmatch(r"(?:NC|NO_CONNECT)(?:[_-]\d+)?", pin.net, re.I):
                    self.issue("NC_CONNECTED", "标明 NC 的引脚连接了网络", part.ref, pin.net)
            if (_kind(part) == "res" and self.values.get(part.ref) == 0
                    and part.nets & (self.rails - self.conflicts) and part.nets & self.grounds):
                self.issue("POWER_SHORT", "零欧电阻直接跨接电源与地", part.ref)
        for net, endpoints in sorted(self.network.items()):
            pins = self.connected[net]
            if not pins:
                continue
            if len(pins) == 1:
                omitted = sorted({p.ref for p, _ in endpoints if p.ref != pins[0][0].ref})
                self.issue("FLOATING_NET", "实装态只有一个引脚连接此网，核实撤装与配置",
                           pins[0][0].ref, net, excluded_dnp=omitted)
            labels = [net.upper(), *(p.name.upper() for _,p in pins)]
            bus = any(re.search(r"(?:^|[_/])(?:SCL|SDA|I2C\d*|OD|OPEN_DRAIN|OPENDRAIN)(?:$|[_/\d])", s) for s in labels)
            button = any(re.search(r"(?:^|[_/])(?:N?RST|RESET|KEY|BTN|BUTTON)(?:$|[_/\d])", s) for s in labels)
            if (bus or button) and net not in self.grounds | self.rails:
                targets = self.rails - self.conflicts if bus else self.rails | self.grounds
                if not any(_kind(r) == "res" and net in r.nets and r.nets & targets
                           and (self.values.get(r.ref) or 0) > 0 for r in self.live):
                    self.warn("PULL_MISSING", "未见上拉" if bus else "未见上下拉，核实片内配置", net=net)

    def ic(self, part):
        # IN/OUT are power pins on regulators only when the part also has a
        # ground and no dedicated supply pin (avoid treating GPIO as power).
        supply = [p for p in part.pins if _power(p.name)]
        ground = [p for p in part.pins if _ground(p.name) or p.name.upper() == "G"]
        if not supply and ground and {"IN", "OUT"} <= {p.name.upper() for p in part.pins}:
            supply = [p for p in part.pins if p.name.upper() in ("IN", "OUT")]
        if supply and all(p.name.upper().startswith("VOUT") for p in supply):
            self.warn("PIN_ROLES_UNKNOWN", "仅识别到输出电源脚，须核实输入供电及网表是否漏脚", part.ref)
        elif not supply or not ground:
            self.warn("PIN_ROLES_UNKNOWN", "供电脚名不完整，部分角色只能按网名推断", part.ref)
        rails = ({p.net for p in supply if p.net and not p.nc} if supply else part.nets & self.rails)
        for pins, connected, code, message in (
            (supply, rails, "IC_POWER", "有源器件缺电源连接"),
            (ground, part.nets & self.grounds, "IC_GROUND", "有源器件缺地连接"),
        ):
            if not connected or any(not p.net or p.nc for p in pins):
                self.issue(code, message, part.ref)
        for net in sorted(rails - self.grounds):
            caps = [c for c in self.live if _kind(c) == "cap" and net in c.nets
                    and c.nets & self.grounds and (self.values.get(c.ref) or 0) > 0]
            if not caps:
                self.issue("DECOUPLING_MISSING", "未找到同电源网到地的有效实装电容", part.ref, net)
                continue
            center = self.bom.get(part.ref, part).xy
            locations = [self.bom.get(c.ref, c).xy for c in caps]
            if center and all(locations):
                nearest = min(math.dist(center, xy) for xy in locations)
                if nearest > self.distance:
                    self.warn("DECOUPLING_FAR", "最近候选电容中心距超过参考值", part.ref, net,
                              actual_mm=round(nearest, 4), rule_mm=self.distance)
            elif center or any(locations):
                self.warn("DISTANCE_UNKNOWN", "去耦位置不完整", part.ref, net)

    def interfaces(self):
        protected = set()
        fused = defaultdict(set)
        for item in self.live:
            if _kind(item) == "clamp" and item.nets & self.grounds:
                protected.update(item.nets - self.grounds)
            if _kind(item) == "fuse" and len(item.nets) == 2:
                for n in item.nets:
                    fused[n].update(item.nets - {n})
        for part in self.live:
            kind = _kind(part)
            if kind == "ic":
                self.ic(part)
            elif kind == "port":
                signals = part.nets - self.grounds - self.rails
                inputs = part.nets & (self.rails - self.conflicts)
                uncovered = signals - protected
                uncovered.update(n for n in inputs if not ({n} | fused[n]) & protected)
                if uncovered:
                    self.warn("ESD_MISSING", "接口未见对应到地保护，需核实外部保护", part.ref,
                              sorted(uncovered)[0], nets=sorted(uncovered))
                for net in sorted(inputs):
                    if not fused[net]:
                        self.warn("FUSE_MISSING", "接口电源未见串联过流保护，核实方向及上游限流", part.ref, net)
            elif kind == "led":
                if not any(_kind(r) == "res" and len(r.nets) == 2 and len(r.nets & part.nets) == 1
                           and (self.values.get(r.ref) or 0) > 0
                           and any(len(self.connected[n]) == 2 for n in r.nets & part.nets)
                           for r in self.live):
                    self.warn("LED_LIMIT_MISSING", "未见明确串联限流电阻，核实恒流驱动", part.ref)


def run(source, bom=None, distance=5.0):
    need(math.isfinite(distance) and distance > 0, "去耦参考距离须为有限正数")
    fmt, parts, rows, hashes = load(source, bom)
    review = Review(parts, rows, distance)
    review.reconcile()
    review.topology()
    review.interfaces()
    counts = {s: sum(i["severity"] == s for i in review.issues) for s in ("error", "warn")}
    status = "error" if counts["error"] else "warn" if counts["warn"] else "pass"
    return {"命令": "circuit", "检查结果": {"pass": "通过", "warn": "警告", "error": "未通过"}[status],
            **({"bom_source": "sheet-only"} if bom is None else {}),
            "status": status, "format": fmt, "sha256": hashes, "release": False,
            "summary": dict(components=len(parts), nets=len(review.network), **counts),
            "issues": review.issues, "max_decoupling_mm": distance,
            "范围": ("" if bom is not None else "仅用图页实装属性，未与独立 BOM 对账。") + "按标注与已识别网络核对。仅有板上毫米坐标时检查中心距，未证保护能力、布局或同版。"}
