"""Run each inspection from its own evidence, then compare like measurements."""
from collections import Counter
from hashlib import sha256
import json
from math import dist, fsum
from pathlib import Path
from time import perf_counter
from zipfile import BadZipFile


_RANK = {"pass": 0, "warn": 1, "unknown": 2, "fail": 3}
_SCOPE = "仅核对文件与名义几何。未核制造公差、装配、电气性能或实物，不构成放行。"


def _engines():
    # Modules and compiled dependencies are loaded only on the geometric path.
    try:
        import numpy
        import shapely
    except (ImportError, OSError) as exc:
        raise ImportError("inspect 和 compare 需要 Shapely、NumPy。请在项目根运行 "
                          'python -m pip install -r requirements-geometry.txt。'
                          "plan、check、guard、fit 可独立使用。") from exc
    if int(shapely.__version__.split(".")[0]) < 2:
        raise ImportError("inspect 和 compare 需要 Shapely 2 或更新版本。")
    from .intake import load
    from .metal.engine import run as metal
    from .assembly.engine import run as assembly
    from .signals.engine import run as signals
    versions = {"shapely": shapely.__version__, "numpy": numpy.__version__}
    return load, {"metal": metal, "assembly": assembly, "signals": signals}, versions


def _validate(stage, report):
    if (not isinstance(report, dict) or report.get("status") not in _RANK
            or not isinstance(report.get("summary"), dict)
            or not isinstance(report.get("findings"), list)):
        raise ValueError(f"{stage} 核验结果缺少有效判定、摘要或明细")
    if stage == "intake":
        summary = report["summary"]
        raw = report.get("raw_drc", {})
        counts = [summary.get(k) for k in ("save_count", "reopen_count", "ratlines", "drc_count")]
        if any(type(n) is not int or n < 0 for n in counts):
            raise ValueError("严格检查数量或飞线数缺失")
        strict = True
        for phase in ("save", "reopen"):
            snap = raw.get(phase, {})
            if not {"schStrict", "pcbStrict", "schDrc", "drc", "ratlines"} <= snap.keys():
                raise ValueError(f"缺少 {phase} 阶段的严格检查原报")
            strict &= (snap["schStrict"] is True and snap["pcbStrict"] is True
                       and snap["schDrc"] == [] and snap["drc"] == []
                       and snap["ratlines"].get("total") == 0)
        if (any(counts) or not strict) and report["status"] != "fail":
            report["status"] = "fail"
            report["findings"].append({"code": "STRICT", "message": "严格检查或飞线未通过"})
    json.dumps(report, allow_nan=False)


def _unknown(code, message):
    return {"status": "unknown", "summary": {}, "findings": [{"code": code, "message": message}]}


def _run(path, full):
    started = perf_counter()
    load, checks, versions = _engines()
    ctx, receipt = load(Path(path))
    _validate("intake", receipt)
    stages = {"intake": receipt}
    errors = []
    for name, check in checks.items():
        if "board" not in ctx:
            stages[name] = _unknown("NO_BOARD", "未能确认原生层号或孔清单，不能进行几何复核")
            continue
        if name != "metal" and not isinstance(ctx.get("cam"), dict):
            stages[name] = _unknown("NO_CAM", "未取得本版扣钻实铜，无法核验")
            continue
        try:
            report = check(ctx)
            _validate(name, report)
            if name == "metal" and not isinstance(ctx.get("cam"), dict):
                raise ValueError("未生成本版扣钻实铜")
        except (ValueError, TypeError, KeyError, IndexError, AttributeError,
                OSError, BadZipFile, ArithmeticError, RuntimeError) as exc:
            # A later input error must never erase the original strict verdict.
            if name == "metal":
                ctx.pop("cam", None)
            reason = f"{name} · {type(exc).__name__} · {exc}"
            errors.append(reason)
            report = _unknown("CHECK_ERROR", reason)
        if not full:
            report = {k: report[k] for k in ("status", "summary", "findings", "scope",
                                              "unverified", "basis") if k in report}
        stages[name] = report
    spec = ctx["spec"]
    layers = receipt.get("layers", {})
    if not full and "records" in layers:
        # The original can always be retrieved by file digest and physical line number.
        layers["records"] = [{k: v for k, v in item.items() if k != "raw"} for item in layers["records"]]
    statuses = [s["status"] for s in stages.values()]
    result = {
        "board": spec["board"], "revision": spec["revision"], "units": spec["units"],
        "proof_sha256": spec["proof_sha256"], "dependencies": versions,
        "status": max(statuses, key=_RANK.get), "complete": "unknown" not in statuses,
        "release": False, "scope": _SCOPE, "stages": stages,
        "issues": [dict(item, stage_name=name) for name, stage in stages.items()
                   for item in stage["findings"]],
        "elapsed_s": round(perf_counter() - started, 6),
    }
    if errors:
        result["errors"] = errors
    if layers.get("synthetic") or receipt.get("cli_version", "").endswith("+synthetic"):
        result.update(synthetic=True, scope="合成格式测试，非实跑或原生重开证据。" + _SCOPE)
    return result, ctx


def inspect(path, *, full=False):
    """Return all original strict findings even in compact mode."""
    return _run(path, full)[0]


def _basis(ctx):
    spec, board = ctx["spec"], ctx["board"]
    raw = (ctx["native"] / "proof.json").read_bytes()
    if sha256(raw).hexdigest() != spec["proof_sha256"]:
        raise ValueError("比较前原生证据摘要发生变化")
    proof = json.loads(raw)
    contents = (ctx["native"] / "readback.json").read_bytes()
    if sha256(contents).hexdigest() != proof["files"]["readback.json"]:
        raise ValueError("比较前原生回读摘要发生变化")
    rb = json.loads(contents)
    # A reopened copy acquires a new session project ID. Board documents retain
    # their IDs across saves, including when only the assembly variant changes.
    identity = [rb[k]["uuid"] for k in ("board", "active", "info")]
    if not all(isinstance(uid, str) and uid.strip() for uid in identity):
        raise ValueError("无有效原生板组、PCB 或原理图标识")
    if spec["units"] != "mm" or board["units"] != "mm":
        raise ValueError("本比较器只支持毫米制几何")
    method = {
        "family": spec["board"], "documents": identity, "schema": spec["schema"],
        "native_version": proof["version"], "units": board["units"], "layers": board["layers"],
        "layer_z_mm": board.get("layer_z_mm"), "rules": board["rules"],
        "profile": ctx["profile"], "options": spec.get("options", {}),
        "intent_units": board.get("intent_units"), "pairs": board["pairs"],
    }
    return method, proof


def _relation(previous, current):
    if current["parent"] == previous["case"]:
        return ("direct" if current["parent_project"] == previous["reopen"]["project"]
                else "parent_mismatch")
    if previous["parent"] == current["case"]:
        return ("reverse" if previous["parent_project"] == current["reopen"]["project"]
                else "parent_mismatch")
    if previous["reopen"]["project"] == current["reopen"]["project"]:
        return "same_project"
    return "unverified"


def _delta(old, new):
    difference = None
    if type(old) in (int, float) and type(new) in (int, float):
        difference = round(new - old, 12)
    return {"before": old, "after": new, "delta": difference}


def _metrics(before, after):
    changes = {}
    for name, stage in before.items():
        a, b = stage["summary"], after[name]["summary"]
        rows = {}
        for k in sorted(a.keys() | b.keys()):
            if k.endswith(("elapsed_s", "runtime_s", "duration_s", "timing_s")):
                continue
            if k not in a or k not in b or type(a[k]) != type(b[k]) or a[k] != b[k]:
                change = _delta(a.get(k), b.get(k))
                if change["delta"] != 0:  # Suppress round-off noise, retain non-numeric changes.
                    rows[k] = change
        if rows:
            changes[name] = rows
    return changes


def _components(before, after):
    def index(board):
        items = {c["ref"]: c for c in board["components"]}
        if len(items) != len(board["components"]):
            raise ValueError("比较时发现重复位号")
        return items

    a, b = index(before), index(after)
    updated = {}
    for ref in sorted(a.keys() & b.keys()):
        p, q = a[ref], b[ref]
        changes = {}
        for k in ("x", "y"):
            if p[k] != q[k]:
                changes[k + "_mm"] = _delta(p[k], q[k])
        for k in ("side", "angle", "fixed", "fit", "assembly", "package", "part_number"):
            if p.get(k) != q.get(k):
                changes[k] = {"before": p.get(k), "after": q.get(k)}
        if changes:
            updated[ref] = changes
    return {"added": sorted(b.keys() - a.keys()), "removed": sorted(a.keys() - b.keys()),
            "updated": updated}


def _trace_gap(tracks):
    """Minimum edge gap of different-net, same-layer nominal round-ended segments."""
    if len({t[0] for t in tracks}) < 2:
        return None
    from shapely.geometry import LineString

    rows = []
    for net, layer, width, p, q in tracks:
        radius = width / 2
        rows.append((min(p[0], q[0]) - radius, max(p[0], q[0]) + radius,
                     layer, net, radius, LineString((p, q))))
    best = float("inf")
    active = []
    for left, right, layer, net, r, segment in sorted(rows, key=lambda item: item[0]):
        active = [row for row in active if left - row[0] <= max(0, best)]
        for _, other_layer, other_net, s, other in active:
            if layer == other_layer and net != other_net:
                best = min(best, segment.distance(other) - r - s)
        active.append((right, layer, net, r, segment))
    return None if best == float("inf") else round(best, 9)


def _tracks(before, after):
    # Count identical geometry as a multiset. Reversing the stored endpoints
    # leaves the copper unchanged. This does not prove native ID retention.
    def inventory(board):
        return Counter((t["net"], t["layer"], t["w"],
                        *sorted((tuple(t["a"]), tuple(t["b"])))) for t in board["tracks"])

    def total(items):
        return round(fsum(dist(x, y) * count for (*_, x, y), count in items.items()), 9)

    a, b = inventory(before), inventory(after)
    return {"count": _delta(sum(a.values()), sum(b.values())),
            "same_geometry": sum((a & b).values()), "removed": sum((a - b).values()),
            "added": sum((b - a).values()), "length_mm": _delta(total(a), total(b)),
            "min_trace_gap_mm": _delta(_trace_gap(a), _trace_gap(b))}


def compare(left, right, *, full=False):
    """Recompute both revisions in this interpreter. Never consume past reports."""
    before, a = _run(left, full)
    after, b = _run(right, full)
    reasons = []
    relation = "unverified"
    complete = before["complete"] and after["complete"]
    wp = any(ctx.get("board", {}).get("geometry_check", {}).get("worklight") for ctx in (a, b))
    trigger = any(ctx.get("board", {}).get("geometry_check", {}).get("trigger") for ctx in (a, b))
    if not complete:
        reasons.append("incomplete")
    for side, report in (("before", before), ("after", after)):
        if any(item["code"].startswith(("INTAKE_", "CAM_", "DRILL_", "PASTE_", "COPPER_", "LAYER_",
                                        "HOLE_")) for item in report["stages"]["intake"]["findings"]):
            reasons.append(side + "_evidence")
    if not reasons:
        base, prev = _basis(a)
        candidate, curr = _basis(b)
        reasons = [k for k in base if base[k] != candidate[k]]
        if not reasons:
            relation = _relation(prev, curr)
            if relation == "parent_mismatch":
                reasons.append("parent_project")
            elif trigger:
                from trigger import PARENTS
                if relation != "direct" or PARENTS.get(curr["case"]) != prev["case"]:
                    reasons.append("direct_parent")
            elif wp:
                from wp_contract import PARENTS
                if relation != "direct" or PARENTS.get(curr["case"]) != prev["case"]:
                    reasons.append("direct_parent")
    status = max(before["status"], after["status"], key=_RANK.get)
    result = {"status": "fail" if reasons else status, "complete": complete, "comparable": not reasons,
              "incomparable_fields": reasons, "relation": relation,
              "release": False, "scope": _SCOPE, "before": before, "after": after,
              "changes": None}
    result["revision"] = [before["revision"], after["revision"]]
    result["issues"] = [dict(item, comparison_side=side, side=item.get("side", side))
                        for side, report in (("before", before), ("after", after))
                        for item in report["issues"]]
    if before.get("synthetic") or after.get("synthetic"):
        result.update(synthetic=True, scope="含合成格式测试，非跨版实跑证据。" + _SCOPE)
    if reasons:
        if not result["issues"]:
            result["issues"].append(dict(code="INCOMPARABLE", message="两版检查依据不兼容", fields=reasons))
        return result
    result["changes"] = {"components": _components(a["board"], b["board"]),
                         "tracks": _tracks(a["board"], b["board"]),
                         "metrics": _metrics(before["stages"], after["stages"])}
    if wp or trigger:
        if trigger:
            from .trigger import compare_images
        else:
            from .wp_delta import compare_images
        measured, problems = compare_images(a, b)
        result["changes"]["manufacturing"] = measured
        if problems:
            result["status"] = "fail"
            result["issues"].extend(problems)
    if relation == "unverified":
        result["note"] = "仅比较同工程的两个快照，未核实直接父子关系，不能归因为一次改版。"
    elif relation in ("direct", "reverse"):
        result["note"] = "声明的父版与上版工程摘要一致。两状态间可以包含多次操作或保存。"
    return result

