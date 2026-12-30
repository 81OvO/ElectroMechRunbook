"""Read-only differential and ground screening after metal.run(ctx)."""
import json
from math import fsum, isfinite

from shapely.errors import GEOSException

from .copper import Copper
from .routes import EPS, chain, measure, number

_SCOPE = ("按声明的两端直线走线和中心距筛查。相邻参考地只核轴线投影，"
          "近地孔只核孔心距和指定层局部铜，未证连续回流、阻抗、延时或实物性能。")


def _pair(board, pads, copper, item, scale, tolerance, findings):
    p, n = item["p"], item["n"]
    if (not all(isinstance(name, str) and name for name in (p, n)) or p == n
            or copper.ground in (p, n)
            or any(not isinstance(item[k], list) or len(item[k]) != 2 for k in ("src", "dst"))):
        raise ValueError("Expected two different signal nets and ordered source/sink pad IDs")
    spacing = scale * number(item["spacing"], "spacing", positive=True)
    skew = scale * number(item["skew"], "skew")
    uncoupled = scale * number(item["max_uncoupled"], "max_uncoupled")
    pos, neg = (chain(board, pads, net, item["src"][i], item["dst"][i]) for i, net in enumerate((p, n)))
    for arm in (pos, neg):
        copper.project(arm, findings)
    data = measure(pos, neg, spacing, tolerance)
    data.update(positive=pos, negative=neg, spacing_mm=spacing, tolerance_mm=tolerance,
                max_uncoupled_mm=uncoupled, max_skew_mm=skew)
    if not (pos["copper_supported"] and neg["copper_supported"]):
        data["status"] = "fail"
    elif data["min_edge_gap_mm"] is not None and data["min_edge_gap_mm"] <= 0:
        data["status"] = "fail"
        findings.append(dict(code="PAIR_TOUCH", severity="fail", nets=[p, n],
            min_edge_gap_mm=data["min_edge_gap_mm"], message=f"{p} 与 {n} 的同层名义线宽相切或相交。"))
    elif (data["parallel_mm"] <= EPS or data["uncoupled_mm"] > uncoupled + EPS
            or data["skew_xy_mm"] > skew + EPS):
        data["status"] = "warn"
        findings.append(dict(code="PAIR_INTENT_LIMIT", severity="warn", nets=[p, n],
            message=(f"{p} 与 {n} 按 {spacing:g} ± {tolerance:g} mm 中心距计，"
                     f"同行 {data['parallel_mm']:.6f} mm，未配对 {data['uncoupled_mm']:.6f} mm"
                     f"（上限 {uncoupled:g}），平面长差 {data['skew_xy_mm']:.6f} mm（上限 {skew:g}）。")))
    else:
        data["status"] = "pass"
    return data


def _run(ctx):
    board = ctx["board"]
    config = ctx.get("profile", {}).get("signals", {})
    if not isinstance(config, dict) or {"pairs", "intent", "signal_legs"}.intersection(config):
        raise ValueError("Expected board.pairs as the sole source of pair intent")
    if "pairs" not in board:
        return dict(status="unknown", summary=dict(applicable=None, pairs=None), scope=_SCOPE,
                    findings=[dict(code="SIGNAL_INTENT_MISSING", severity="unknown",
                                   message="缺少差分端点声明，无法区分无差分与漏项。")])
    if not isinstance(board["pairs"], list):
        raise ValueError("Expected a list of signal pairs")
    if board.get("geometry_check", {}).get("trigger"):
        from ..trigger import references
        return references(ctx)
    if not board["pairs"]:
        return dict(status="pass", summary=dict(applicable=False, pairs=0, signal_legs=0),
                    applicability="not_applicable", scope="本设计声明无差分，差分与对应回流筛查不适用。",
                    findings=[], pairs=[])
    scale = {"um": .001, "mm": 1.}.get(board["intent_units"])
    if not scale:
        raise ValueError("Expected um or mm for pair dimensions")
    z = board.get("layer_z_mm")
    if z is not None and (len(z) != board["layers"] or any(type(x) not in (float, int) or not isfinite(x)
                                                         for x in z) or any(a >= b for a, b in zip(z, z[1:]))):
        raise ValueError("Invalid copper layer heights")
    tolerance = number(config.get("spacing_tolerance_mm", .025), "spacing_tolerance_mm")
    copper = Copper(ctx, config)
    pads = {}
    for part in board["components"]:
        for pad in part["pads"]:
            if pad["uid"] in pads:
                raise ValueError("Duplicate pad ID")
            pads[pad["uid"]] = pad
    seen, findings, pairs = set(), [], []
    for item in board["pairs"]:
        if {item["p"], item["n"]} & seen:
            raise ValueError("Signal net reused across differential pairs")
        seen.update((item["p"], item["n"]))
        pairs.append(_pair(board, pads, copper, item, scale, tolerance, findings))
    if not z:
        findings.append(dict(code="PAIR_NO_STACK", severity="warn",
                             message="未提供铜层中心高度，三维长度与长差留空。"))
    summary, screen = copper.nearby(findings)
    legs = [row[k] for row in pairs for k in ("positive", "negative")]
    summary.update(applicable=True, pairs=len(pairs), signal_legs=len(legs),
                   spacing_tolerance_mm=tolerance,
                   min_nominal_edge_gap_mm=min((r["min_edge_gap_mm"] for r in pairs
                                                if r["min_edge_gap_mm"] is not None), default=None),
                   signal_legs_on_copper=sum(s["copper_supported"] for s in legs),
                   intent_pairs_ok=sum(r["status"] == "pass" for r in pairs),
                   max_skew_xy_mm=max(r["skew_xy_mm"] for r in pairs),
                   max_skew_3d_mm=max(r["skew_3d_mm"] for r in pairs) if z else None,
                   intent_max_uncoupled_mm=max(r["uncoupled_mm"] for r in pairs),
                   min_parallel_mm=min(r["parallel_mm"] for r in pairs),
                   axis_off_gnd_mm=fsum(s["axis_off_gnd_mm"] for s in legs),
                   longest_gap_mm=max(s["longest_gap_mm"] for s in legs),
                   transitions=sum(len(s["changes"]) for s in legs))
    status = "fail" if any(f["severity"] == "fail" for f in findings) else "warn" if findings else "pass"
    return dict(status=status, summary=summary, findings=findings, pairs=pairs, via_screen=screen, scope=_SCOPE,
                basis="同层同向、同一侧、不重叠的平行投影。未配对量取较长臂减同行长度，长差上限用于平面长度。"
                      "中心距默认容差为示例筛查参数，不代表工艺标准。近地孔要求各指定层孔环中线和盘外 0.010 mm "
                      "探测圆上的一段弧位于同一块接地铜内。")


def run(ctx):
    """Return a JSON report without trusting precomputed route or ground results."""
    try:
        result = _run(ctx)
        json.dumps(result, allow_nan=False)
        return result
    except (KeyError, AttributeError, TypeError, IndexError, ArithmeticError, GEOSException) as exc:
        raise ValueError(f"Invalid signal evidence ({type(exc).__name__}): {exc}") from exc
