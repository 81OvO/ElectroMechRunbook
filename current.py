"""Optional current-v1. Resolve the declared loop against this inspection's CAM."""
from collections import defaultdict
from decimal import Decimal
from fractions import Fraction
import re


_UNITS = dict(length="mm", current="mA", voltage="uV", resistance="uohm", temperature="degC")
_SCOPE = ("仅在指定工作温度、两节点等电位、单一负载和给定阻值下核对局部并联孔束的直流分流。"
          "未实测镀厚、阻值、接点、工况或温升，不能据此判定实际载流安全或放行。")
_PATHS = ("supply", "return")
_LABELS = ("board", "revision", "proof_sha256", "archive_sha256", "loop",
           "limit_source", "resistance_source")
_VALUES = ("temperature_degC", "load_mA", "limit_each_mA", "budget_uV")
_COMMON = (*_PATHS, "contacts")


def _check(condition, path):
    if not condition:
        raise ValueError(f"current-v1 参数、单位或格式错误，{path}")


def _number(value, path, *, positive=True):
    _check(type(value) in (int, float, Decimal), path)
    num = Decimal(str(value)) if type(value) is float else Decimal(value)
    _check(num.is_finite() and (not positive or num > 0), path)
    if not num:
        return Fraction(0)
    # Bound the exact rational operands before constructing powers of ten.
    _check(-24 <= num.adjusted() <= 24 and len(num.as_tuple().digits) <= 36, path)
    return Fraction(num)


def _label(value, path):
    _check(isinstance(value, str) and value and value == value.strip()
           and value.isprintable() and len(value) <= 512, path)


def _layers(ids, path):
    _check(isinstance(ids, list) and ids and all(type(i) is int and i > 0 for i in ids)
           and ids == sorted(set(ids)), path)


def _missing(data):
    """Invalid values raise even when another, unrelated item is unknown."""
    missing = []

    def fields(obj, keys, path="", optional=()):
        _check(isinstance(obj, dict) and not (obj.keys() - set(keys) - set(optional)), path or "$")
        for key in keys:
            if obj.get(key) is None:
                missing.append(path + key)

    fields(data, ("schema", "units", *_LABELS, *_VALUES, *_PATHS, "bundle",
                  "common_uohm", "via_uohm", "drop_one"))
    _check(data.get("schema") == "current-v1", "schema")
    _check(data.get("units") == _UNITS, "units")
    for key in _LABELS:
        value = data.get(key)
        if value is None:
            continue
        if (key.endswith("_source") and isinstance(value, str)
                and value.strip().casefold() in {"", "unknown", "n/a", "none", "?", "-", "待证", "未知", "无"}):
            missing.append(key)
            continue
        _label(value, key)
        if key.endswith("_sha256"):
            _check(re.fullmatch("[0-9a-f]{64}", value), key)
    for key in _VALUES:
        if data.get(key) is not None:
            temp = key == "temperature_degC"
            value = _number(data[key], key, positive=not temp)
            _check(not temp or value > Fraction(-27315, 100), key)
    if data.get("drop_one") is not None:
        _check(type(data["drop_one"]) is bool, "drop_one")
    common = data.get("common_uohm")
    if common is not None:
        fields(common, _COMMON, "common_uohm.")
        for key, value in common.items():
            if value is not None:
                _number(value, f"common_uohm.{key}")

    for path in _PATHS:
        item = data.get(path)
        if item is None:
            continue
        fields(item, ("net", "pads"), path + ".")
        if item.get("net") is not None:
            _label(item["net"], path + ".net")
        pads = item.get("pads")
        if pads is not None:
            _check(isinstance(pads, list) and len(pads) == 2 and pads[0] != pads[1], path + ".pads")
            for pad in pads:
                _label(pad, path + ".pads")

    bundle = data.get("bundle")
    ids = set()
    if bundle is not None:
        fields(bundle, ("path", "at", "bus_layers", "assume_equipotential", "vias"),
               "bundle.", ("common_via", "common_slot"))
        if bundle.get("path") is not None:
            _check(bundle["path"] in _PATHS, "bundle.path")
        if bundle.get("at") is not None:
            _label(bundle["at"], "bundle.at")
        if bundle.get("bus_layers") is not None:
            _layers(bundle["bus_layers"], "bundle.bus_layers")
        if bundle.get("assume_equipotential") is not None:
            _check(type(bundle["assume_equipotential"]) is bool, "bundle.assume_equipotential")
        if bundle.get("vias") is not None:
            rows = bundle["vias"]
            _check(isinstance(rows, list) and len(rows) <= 64, "bundle.vias")
            if not rows:
                missing.append("bundle.vias")
            for index, row in enumerate(rows):
                path = f"bundle.vias[{index}]."
                fields(row, ("id", "xy_mm", "span"), path)
                if row.get("id") is not None:
                    tag = row["id"]
                    _label(tag, path + "id")
                    _check(tag not in ids, path + "id 重复")
                    ids.add(tag)
                if row.get("span") is not None:
                    _layers(row["span"], path + "span")
                    _check(len(row["span"]) == 2, path + "span")
                xy = row.get("xy_mm")
                if xy is not None:
                    _check(isinstance(xy, list) and len(xy) == 2, path + "xy_mm")
                    for coordinate in xy:
                        _number(coordinate, path + "xy_mm", positive=False)
        if bundle.get("common_via") is not None:
            _label(bundle["common_via"], "bundle.common_via")
            _check(bundle["common_via"] not in ids, "bundle.common_via 与支路 ID 重复")
        if "common_slot" in bundle:
            _label(bundle["common_slot"], "bundle.common_slot")
            _check("common_via" not in bundle and bundle["common_slot"] not in ids, "bundle.common_slot")
    ohms = data.get("via_uohm")
    if ohms is not None:
        _check(isinstance(ohms, dict), "via_uohm")
        for tag, value in ohms.items():
            _label(tag, "via_uohm")
            if value is not None:
                _number(value, f"via_uohm.{tag}")
        if ids and not any(k.startswith("bundle.vias") for k in missing):
            _check(not ohms.keys() - ids, "via_uohm 含未声明支路")
        missing.extend(f"via_uohm.{tag}" for tag in sorted(ids) if ohms.get(tag) is None)
    return missing


class _Blocked(Exception):
    def __init__(self, code, path, message):
        self.issue = dict(code=code, path=path, message=message)


def _require(condition, code, path, message):
    if not condition:
        raise _Blocked(code, path, message)


_FIXTURE_SCOPE = ("纯合成两层孔束试片。仅复算合成 Gerber 与钻表，无原生工程、CLI 严检、"
                  "制造或首件实测证据，不构成放行。")


def _coupon(count):
    """The whole supported fixture family, in mm. No board supplied by the sidecar."""
    def pad(i, x, y, layer, net):
        poly = [[x+dx*.1, y+dy*.1] for dx, dy in ((-1,-1), (1,-1), (1,1), (-1,1))]
        return dict(pin=i, uid=f"J.{i}", net=net, layers=[layer], x=x, y=y, drill=0,
                    w=.2, h=.2, shape="rect", poly=poly)

    end = 4
    pads = [pad(1, 0, 0, 1, "PLAIN"), pad(2, end, 0, 1, "PLAIN"),
            pad(3, 0, 2, 1, "VIA_RAIL"), pad(4, end, 2, 2, "VIA_RAIL")]
    vias = [dict(x=x, y=2, net="VIA_RAIL", d=.4, drill=.2, lo=1, hi=2)
            for x in range(1, count + 1)]
    tracks = [dict(layer=1, net="PLAIN", a=[0, 0], b=[end, 0], w=.1),
              dict(layer=1, net="VIA_RAIL", a=[0, 2], b=[3, 2], w=.1),
              dict(layer=2, net="VIA_RAIL", a=[1, 2], b=[end, 2], w=.1)]
    return dict(id="ParallelCoupon", units="mm", layers=2, nets=["PLAIN", "VIA_RAIL"],
                components=[dict(ref="J", pads=pads)], tracks=tracks, vias=vias, zones=[],
                rules={"clearance": .2},
                loops=[dict(name="rail", power=["J.1","J.2"], ground=["J.3","J.4"])])


def fixture(path):
    """Read a fixed synthetic coupon and its sibling ZIP. Never emulate native intake."""
    from hashlib import sha256
    from pathlib import Path
    from emrgeo.evidence import loads
    from emrgeo.review import _engines

    path = Path(path)
    raw = path.read_bytes()
    spec = loads(raw)
    _check(isinstance(spec, dict) and spec.keys() == {
        "schema", "board", "revision", "units", "via_count", "archive_sha256"
    }, "fixture")
    n = spec["via_count"]
    digest = spec["archive_sha256"]
    _check(spec["schema"] == "current-fixture-v1" and type(n) is int and n in (2, 3)
           and spec["board"] == "ParallelCoupon" and spec["units"] == "mm"
           and spec["revision"] == f"SYNTHETIC-{n}" and isinstance(digest, str)
           and re.fullmatch("[0-9a-f]{64}", digest), "fixture")
    archive = path.with_name(f"synthetic-{n}.zip")
    _check(not archive.is_symlink() and archive.is_file(), "fixture.archive")
    proof = sha256(raw).hexdigest()
    ctx = dict(spec=dict(spec, proof_sha256=proof), board=_coupon(n),
               archive=archive, archive_sha256=digest)
    _, checks, dependencies = _engines()
    # The metal engine checks the digest of the very bytes it decodes.
    issues = []
    try:
        metal = checks["metal"](ctx)
    except ValueError as exc:
        issues.append(dict(code="UNKNOWN", path=archive.name, message=str(exc)))
        metal = dict(status="unknown", findings=issues, summary={})
    origin = dict(status="pass", synthetic=True, native_verified=False, release=False,
                  scope=_FIXTURE_SCOPE, proof_sha256=proof, archive_sha256=digest,
                  archive=archive.name, via_count=n)
    result = dict(board=spec["board"], revision=spec["revision"], proof_sha256=proof,
                  status=metal["status"], complete=metal["status"] != "unknown",
                  stages=dict(fixture=origin, metal=metal), issues=issues,
                  units="mm", dependencies=dependencies, scope=_FIXTURE_SCOPE,
                  synthetic=True, native_verified=False, release=False)
    return result, ctx


# Fixed port experiment, independent of the sidecar. No physical test or load is implied.
_WM_LOOP = dict(name="WM_USB_PORTS", power=["J1.A4+B9", "F1.1"], ground=["D1.A", "J1.A1+B12"])


def _snapshot(data, ctx, result):
    """Require the inspected proof and the post-drill archive from that same proof."""
    spec, board = ctx["spec"], ctx["board"]
    synthetic = spec.get("schema") == "current-fixture-v1"
    origin = "fixture" if synthetic else "intake"
    intake, metal = (result["stages"][name] for name in (origin, "metal"))
    _require(not synthetic or (result.get("synthetic") is True and result.get("native_verified") is False
                               and intake["synthetic"] is True and intake["native_verified"] is False),
             "MISMATCH", "fixture", "合成试片标记缺失")
    for key in ("board", "revision", "proof_sha256"):
        _require(data[key] == spec[key] == result[key], "MISMATCH", key, "附表和检查版本不符")
    _require(intake["status"] == "pass" and intake["proof_sha256"] == data["proof_sha256"],
             "UNKNOWN", "stages." + origin, "同版输入证据或严格检查未通过")
    cam = ctx.get("cam")
    _require(cam and cam["mode"] == "raw" and cam["post_drill"] is True
             and cam["additional_model_copper"] is False
             and cam["plates_inferred_from_board"] is False and cam["named_only"] is True,
             "UNKNOWN", "stages.metal", "缺少按同次实导文件扣钻的铜岛")
    _require(data["archive_sha256"] == ctx["archive_sha256"] == cam["archive_sha256"]
             == intake["archive_sha256"] == metal["binding"]["archive_sha256"],
             "MISMATCH", "archive_sha256", "清单和制造包摘要不符")
    _require(spec["units"] == board["units"] == cam["units"] == "mm"
             and cam["id"] == board["id"] == data["board"] and cam["layers"] == board["layers"],
             "MISMATCH", "board", "板名、单位或层数不符")
    planned = board["loops"]
    if (board["id"], spec["revision"]) == ("WorklightA", "WM"):
        _require(not synthetic and board["layers"] == 2 and not planned
                 and board["geometry_check"]["worklight"] and board["geometry_check"]["native_verified"],
                 "UNKNOWN", "loop", "需要原生 WM 双层实件与独立端口约定")
        planned = [_WM_LOOP]
        _require(data["bundle"]["path"] == "return" and data["bundle"]["at"] == "D1.A"
                 and data["bundle"].get("common_slot") == "J1.SH1",
                 "MISMATCH", "bundle", "WM 仅核 D1.A 回地孔束及 J1.SH1 共用镀槽")
    else:
        _require("common_slot" not in data["bundle"], "OUT_OF_SCOPE", "bundle.common_slot",
                 "共用镀槽只适用于 WM 端口算例")
    loops = [item for item in planned if item["name"] == data["loop"]]
    _require(len(loops) == 1 and loops[0]["power"] == data["supply"]["pads"]
             and loops[0]["ground"] == data["return"]["pads"]
             and data["supply"]["net"] != data["return"]["net"],
             "MISMATCH", "loop", "同版计划中无唯一对应的有向供回端点")
    for path in _PATHS:
        name = data[path]["net"]
        _require(name in board["nets"], "MISMATCH", path, "板图无该网络")
        _require(name not in metal["opens"] and name not in cam["opens"],
                 "OPEN", path, "实铜网络未接通")
    _require(metal["status"] in ("pass", "warn") and not cam["physical_shorts"],
             "UNKNOWN", "stages.metal", "实铜证据有缺陷或存在短路")
    _require(not cam["ties"] and data["bundle"]["assume_equipotential"],
             "OUT_OF_SCOPE", "bundle", "需要无网络短接器的两等电位节点模型")
    return board, metal, cam


def _wm_drills(board, drills, vias):
    """Bind the four plated slots independently. Never count them as round vias."""
    from wp_contract import DRILLS

    slots = {p["uid"]: p for part in board["components"] for p in part["pads"]
             if p["net"] == "GND" and p["drill"]}
    _require(slots.keys() == {k for k in DRILLS if k.startswith("J1.SH")}
             and len(drills) == len(vias) + len(slots)
             and {d["expected"] for d in drills} == vias.keys() | slots.keys(),
             "MISMATCH", "return", "WM 接地圆孔或四个镀槽的集合不符")
    for d in drills:
        tag = d["expected"]
        _require(d["plated"] is True and (d["lo"], d["hi"]) == (1, 2)
                 and d["layers"] == [1, 2], "MISMATCH", tag, "WM 接地孔槽未跨两层")
        if tag in slots:
            pad = slots[tag]
            x, y, width, height = DRILLS[tag]
            dy = (height - width) / 2
            ends = [[x, round(y-dy, 3)], [x, round(y+dy, 3)]]
            _require(pad["plated"] and pad["layers"] == [1, 2]
                     and (pad["x"], pad["y"], pad["drill_w"], pad["drill_h"]) == DRILLS[tag]
                     and sorted([d["a"], d["b"]]) == ends and d["d"] == width and d["xy"] == [x,y],
                     "MISMATCH", tag, "镀槽位置或尺寸不符")
        else:
            via = vias[tag]
            # Native WP centres and diameters use a 0.0001 mil grid. Match the
            # exported drill and the native observation on that same grid.
            _require((via["lo"], via["hi"]) == (1, 2) and d["a"] == d["b"] == d["xy"]
                     and all(round(via[key]/.00000254) == round(value/.00000254)
                             for key, value in zip(("x", "y", "drill"), [*d["xy"], d["d"]])),
                     "MISMATCH", tag, "WM 实钻与原生过孔不符")
    return slots


def _resolve(path, data, board, metal, cam):
    """Recover the actual island at each pad and every plated wall on this net."""
    from emrgeo.metal import image, topology

    name, pads = data[path]["net"], data[path]["pads"]
    group = metal["nets"][name]
    _require(group["connected"] and len(group["groups"]) == 1, "OPEN", path, "供回铜网断开")
    images = {layer: [] for layer in range(1, board["layers"] + 1)}
    for fill in cam["fills"]:
        if fill["net"] == name:
            images[fill["layer"]].append(image.as_polygon(fill))
    copper = topology.Copper(images)
    endpoints = {}
    for uid in pads:
        term = metal["terminals"][uid]
        lands = [p for part in board["components"] for p in part["pads"] if p["uid"] == uid]
        _require(len(lands) == 1 and lands[0]["net"] == name == term["net"],
                 "MISMATCH", path, f"{uid} 不在指定网络")
        land = lands[0]
        _require(term["complete"] and len(term["roots"]) == 1
                 and uid in group["groups"].get(str(term["roots"][0]), ()),
                 "OPEN", path, f"{uid} 端点没有完整接入")
        _require(len(land["layers"]) == 1 and not land["drill"],
                 "OUT_OF_SCOPE", path, "仅支持单层无孔供回端点")
        layer = land["layers"][0]
        hits = list(copper.contacts(layer, image.as_polygon(land)))
        _require(len(hits) == 1, "UNKNOWN", path, f"{uid} 未唯一接入实铜岛")
        endpoints[uid] = dict(layer=layer, xy_mm=[land["x"], land["y"]], island=hits[0],
                              root=term["roots"][0])

    # Reuse the full-wall test, not pad-centre distance or net labels alone.
    # plate() updates its drill rows. Keep the original CAM snapshot immutable.
    drills = [dict(d) for d in cam["drills"] if d["net"] == name]
    vias = {f"v{i}": v for i, v in enumerate(board["vias"]) if v["net"] == name}
    wm = board["id"] == "WorklightA" and data["revision"] == "WM" and name == "GND"
    slots = _wm_drills(board, drills, vias) if wm else {}
    _require(wm or (len(drills) == len(vias) and {d["expected"] for d in drills} == vias.keys()),
             "OUT_OF_SCOPE", path, "孔表不一致或包含非过孔的跨层连接")
    links = {}
    incidence = defaultdict(set)
    if drills:
        failures = []
        for d in ([] if wm else drills):
            v = vias[d["expected"]]
            _require(d["plated"] is True and d["a"] == d["b"] == d["xy"]
                     and (d["lo"], d["hi"]) == (v["lo"], v["hi"]) == (1, board["layers"])
                     and d["layers"] == list(images)
                     and d["xy"] == [v["x"], v["y"]] and d["d"] == v["drill"],
                     "MISMATCH", d["expected"], "孔位、孔径、金属化或层跨未与板图过孔相符")
        tools = image.drill_images(drills, board["layers"], failures)
        contacts = copper.plate(tools, drills, failures)
        _require(not failures, "UNKNOWN", path, "扣钻实铜未证每层完整孔壁接触")
        for d, nodes in zip(drills, contacts):
            tag = d["expected"]
            links[tag] = dict(id=tag, net=name, xy_mm=d["xy"], span=[d["lo"], d["hi"]],
                              drill_mm=d["d"], cam_drill_index=d["index"],
                              islands={str(copper.pieces[n]["layer"]): n for n in nodes})
            if tag in slots:
                links[tag].update(kind="plated_slot", ends_mm=[d["a"], d["b"]])
            for n in nodes:
                incidence[n].add(tag)
    a, b = (endpoints[uid]["island"] for uid in pads)
    _require(copper.graph.root(a) == copper.graph.root(b), "OPEN", path, "重建实铜后端点断开")
    return dict(net=name, endpoints=endpoints), links, incidence


def _bind(data, ctx, result):
    board, metal, cam = _snapshot(data, ctx, result)
    bundle = data["bundle"]
    path = bundle["path"]
    other = next(k for k in _PATHS if k != path)
    plain, extra, _ = _resolve(other, data, board, metal, cam)
    _require(not extra, "OUT_OF_SCOPE", other, "共用另一侧须为单层直连，不能再含孔网")
    side, links, incidence = _resolve(path, data, board, metal, cam)
    at = bundle["at"]
    pads = side["endpoints"]
    _require(at in pads, "MISMATCH", "bundle.at", "孔束近端不在所选路径")
    near = pads[at]["island"]
    far = next(item["island"] for uid, item in pads.items() if uid != at)
    _require(near != far, "OUT_OF_SCOPE", path, "端点已同岛直连，孔束被旁路")
    tags = [row["id"] for row in bundle["vias"]]
    for row in bundle["vias"]:
        tag = row["id"]
        _require(tag in links and "kind" not in links[tag] and row["span"] == links[tag]["span"]
                 and all(_number(x, tag, positive=False) == _number(y, tag, positive=False)
                         for x, y in zip(row["xy_mm"], links[tag]["xy_mm"])),
                 "MISMATCH", tag, "孔 ID、孔位、网络或层跨与制造包不符")
    # The entire set leaving the near island is the cut. Every branch must
    # also terminate on the very same bus islands, not merely the same net.
    _require(incidence[near] == set(tags), "OUT_OF_SCOPE", "bundle.vias",
             "孔束与近端实铜岛所接全部过孔不一致，可能混岛或遗漏旁路")
    layers = bundle["bus_layers"]
    _require(all(i <= board["layers"] and i != pads[at]["layer"] for i in layers),
             "MISMATCH", "bundle.bus_layers", "等电位端层号与孔束不符")
    bus = {str(i): links[tags[0]]["islands"][str(i)] for i in layers}
    for layer, node in bus.items():
        _require(all(links[t]["islands"][layer] == node for t in tags),
                 "OUT_OF_SCOPE", "bundle.bus_layers", "存在线路分叉，各孔未接入同一远端铜岛")
        if len(layers) > 1:
            planes = {(z["net"], z["layer"]) for z in board["zones"]}
            _require((side["net"], int(layer)) in planes
                     and incidence[node] == incidence[next(iter(bus.values()))],
                     "OUT_OF_SCOPE", "bundle.bus_layers", "多层公共面缺少相同孔集或原生平面依据")
    slot = bundle.get("common_slot")
    common = slot or bundle.get("common_via")
    if far in bus.values():
        _require(common is None, "MISMATCH", "bundle.common_via", "远端已在公共面，不能另计共用孔")
    else:
        _require(common is not None, "UNKNOWN", "bundle.common_via", "缺少另一端至公共面的共用孔")
        _require(incidence[far] == {common} and all(common in incidence[n] for n in bus.values()),
                 "OUT_OF_SCOPE", "bundle.common_via", "共用孔不能唯一连接另一端与公共面")
    # Extra annular islands may be leaves. A further shared island is an
    # unmodelled node, so no two-node calculation is admissible.
    known = {near, far, *bus.values()}
    _require(all(node in known or len(edges) == 1 for node, edges in incidence.items()),
             "OUT_OF_SCOPE", path, "发现额外跨孔节点，需要独立网状求解")
    evidence = {path: side, other: plain, "loop": data["loop"], "near_pad": at,
            "bus_islands": bus, "bundle_path": path, "vias": [links[t] for t in tags],
            "common_via": None if slot else links.get(common), "assume_equipotential": True}
    if slot:
        evidence.update(common_slot=links[slot], scope=(
            "仅 WM 的 VBUS 顶层直连与 D1.A 回地双孔。假设独立端口负载、单侧接触，"
            "J1.SH1 镀槽计入共用回阻。未计算共用槽开路、其他负载或整机载流。"))
    return evidence


def _cases(data, evidence, issues):
    load, limit, budget = (_number(data[k], k) for k in ("load_mA", "limit_each_mA", "budget_uV"))
    common = sum(_number(data["common_uohm"][k], k) for k in _COMMON)
    g = {k: 1 / _number(v, k) for k, v in data["via_uohm"].items()}
    tags = [row["id"] for row in evidence["vias"]]
    cases = []
    for failed in [None] + (tags if data["drop_one"] else []):
        live = [tag for tag in tags if tag != failed]
        case = dict(mode="normal" if failed is None else "drop_one", failed=failed,
                    survivors=live, branches=[], status="fail", drop_uV=None,
                    drop_over_uV=None, drop_ok=None, conservation=None)
        cases.append(case)
        if not live:
            issues.append(dict(code="OPEN", path="bundle.vias", failed=failed,
                               message="唯一支路开路，无稳态通路，电流和压降不可计算"))
            continue
        count = len(issues)
        conductance = sum(g[tag] for tag in live)
        parallel = 1 / conductance
        # mA * micro-ohm / 1000 = microvolt.
        drop = load * (common + parallel) / 1000
        case.update(drop_uV=float(drop), drop_uV_exact=str(drop), drop_ok=drop <= budget,
                    common_uohm=float(common), parallel_uohm=float(parallel),
                    drop_over_uV=float(max(0, drop-budget)), drop_over_uV_exact=str(max(0, drop-budget)))
        if drop > budget:
            issues.append(dict(code="DROP_OVER", path="budget_uV", failed=failed,
                               over_uV=float(drop-budget), over_uV_exact=str(drop-budget),
                               message="回路总压降超限"))
        total = Fraction(0)
        for via in evidence["vias"]:
            tag = via["id"]
            if tag == failed:
                continue
            current = load * g[tag] / conductance
            total += current
            branch = dict(id=tag, xy_mm=via["xy_mm"], span=via["span"],
                          current_mA=float(current), current_mA_exact=str(current),
                          resistance_uohm=float(1 / g[tag]), over_mA=float(max(0, current-limit)),
                          over_mA_exact=str(max(0, current-limit)), ok=current <= limit)
            case["branches"].append(branch)
            if current > limit:
                issues.append(dict(code="VIA_OVER", path=f"via_uohm.{tag}", failed=failed, via=tag,
                                   over_mA=branch["over_mA"], over_mA_exact=str(current-limit),
                                   message="存活支路电流超限"))
        case["conservation"] = dict(exact=total == load, sum_mA=float(total),
                                    sum_mA_exact=str(total), error_mA=float(total-load))
        if total != load:
            issues.append(dict(code="KCL", path="load_mA", failed=failed, message="电流不守恒"))
        if len(issues) == count:
            case["status"] = "pass"
    return cases


def evaluate(data, ctx, result):
    """No file rereads or trusted verdicts from the sidecar. Invalid inputs raise."""
    missing = _missing(data)
    issues = [dict(code="UNKNOWN", path=k, message="缺少模型参数或同版证据") for k in missing]
    report = dict(schema="current-v1", status="unknown", revision=result["revision"],
                  board=result["board"], proof_sha256=result["proof_sha256"],
                  archive_sha256=ctx.get("archive_sha256"), units=_UNITS.copy(), scope=_SCOPE,
                  issues=issues, release=False, evidence=None, cases=[], summary={"cases": 0})
    if ctx.get("spec", {}).get("schema") == "current-fixture-v1":
        report.update(synthetic=True, native_verified=False, scope=_FIXTURE_SCOPE + _SCOPE)
    elif result.get("synthetic") is True:
        report.update(synthetic=True, native_verified=False,
                      scope="含合成原生格式记录，未证真实 CLI 复现。" + _SCOPE)
    if missing:
        return report
    try:
        evidence = _bind(data, ctx, result)
    except _Blocked as exc:
        issues.append(exc.issue)
        if exc.issue["code"] in ("OPEN", "MISMATCH"):
            report["status"] = "fail"
        return report
    except (KeyError, IndexError, TypeError, ValueError, AttributeError) as exc:
        issues.append(dict(code="UNKNOWN", path="stages.metal",
                           message=f"同版连接或实铜证据不完整，{exc}"))
        return report

    cases = _cases(data, evidence, issues)
    exact = {key: str(data[key]) for key in _VALUES}
    for key in ("common_uohm", "via_uohm"):
        exact[key] = {name: str(value) for name, value in data[key].items()}
    report.update(status="fail" if issues else "pass", cases=cases, evidence=evidence,
                  assumptions={**{key: float(data[key]) for key in _VALUES},
                               "common_uohm": {k: float(v) for k, v in data["common_uohm"].items()},
                               "exact": exact,
                               "drop_one": data["drop_one"], "limit_source": data["limit_source"],
                               "resistance_source": data["resistance_source"]},
                  summary=dict(cases=len(cases), branches=len(evidence["vias"]),
                               passed=sum(row["status"] == "pass" for row in cases),
                               drop_one=data["drop_one"]))
    return report
