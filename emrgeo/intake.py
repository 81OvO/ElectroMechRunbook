"""Load a self-contained inspection manifest and retain both native verdicts."""
from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path
import re
from zipfile import BadZipFile

from layers import LayerError
from layer_capture import capture, screen

from .board import adapt
from .evidence import bindings, index, loads, require


_EXPORTS = {"JLCEDA": "JLCEDA.net", "Protel2": "Protel2.net", "gerber": "gerber.zip",
            "default": "default.csv", "bom": "bom.csv", "mil": "mil.csv", "pnp": "pnp.csv"}
_STRICT = ("schDrc", "schStrict", "drc", "pcbStrict", "ratlines")


def _digest(data):
    return sha256(data).hexdigest()


def _hex(value):
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value) is not None


def _tree(folder):
    """Only read ordinary files in this capture. Never follow names supplied by maps."""
    require(folder.is_dir(), "缺少 native 目录")
    files = {}
    for path in [folder, *folder.rglob("*")]:
        name = path.relative_to(folder).as_posix()
        require(not path.is_symlink() and not getattr(path, "is_junction", lambda: False)()
                and path.resolve().is_relative_to(folder.parent), f"不支持链接或越界路径 {name}")
        if not path.is_dir():
            require(path.is_file(), f"不是常规文件 {name}")
            files[name] = path.read_bytes()
    required = {*_EXPORTS.values(), "project/project.eprj3", "plan.json", "readback.json", "proof.json"}
    require(required <= files.keys(), f"缺少同版证据 {sorted(required - files.keys())}")
    return files


def _bind(files, spec, proof, rb, issue):
    hashes = {name: _digest(data) for name, data in files.items()}
    expected = proof["files"]
    require(isinstance(expected, dict) and all(_hex(d) for d in expected.values()), "文件摘要格式错误")
    require("proof.json" not in expected, "proof.json 不可在自身文件表内")
    for name in sorted(set(files) | set(expected)):
        want = spec["proof_sha256"] if name == "proof.json" else expected.get(name)
        if hashes.get(name) != want:
            issue("INTAKE_DIGEST", f"native/{name} 缺件、多件或 SHA256 不符",
                  expected=want, actual=hashes.get(name))
    project = {k[8:]: v for k, v in hashes.items() if k.startswith("project/")}
    for stage in ("save", "reopen"):
        step = proof[stage]
        require(isinstance(step["action"], str) and step["action"].strip() and type(step["exit"]) is int,
                f"{stage} 动作或退出码缺失")
        if step["exit"]:
            issue("INTAKE_EXIT", f"{stage} 的 CLI 调用异常退出", exit=step["exit"])
        if step["project"] != project:
            issue("INTAKE_PROJECT", f"{stage} 的工程清单与 project/ 实件不符")
    parent = proof["parent"]
    upstream = proof.get("parent_project")
    if parent is not None:
        require(isinstance(parent, str) and parent.strip() and parent != proof["case"]
                and isinstance(upstream, dict) and "project.eprj3" in upstream
                and all(_hex(d) for d in upstream.values()), "父版工程清单格式错误")
    else:
        require(upstream is None, "无父版却包含父版摘要")
    exports = index(rb["files"], "key")
    require(exports.keys() == _EXPORTS.keys(), "导出目录与回读文件集合不符")
    for key, name in _EXPORTS.items():
        record, data = exports[key], files[name]
        if (record["sha256"] != hashes[name] or record["size"] != len(data)
                or record["prefix"] != data[:8].hex()):
            issue("INTAKE_EXPORT", f"native/{name} 与重开实导的长度、前缀或 SHA256 不符")
    if "plan_sha256" in rb and rb["plan_sha256"] != hashes["plan.json"]:
        issue("INTAKE_PLAN", "plan.json 与回读的设计摘要不符")
    return hashes


def _operations(files, proof, plan, save, rb, issue):
    """Match argument files, captured document IDs and the archived strict call forms."""
    # The three values describe PCB save, schematic save and imported changes.
    results = {"place": (True, None, None), "move": (True, None, None),
               "persist": (True, True, None), "save": (True, True, True),
               "capture": (None, None, None)}
    common = []
    for stage, data in (("save", save), ("reopen", rb)):
        row = proof[stage]
        op, arg = f"evidence/{stage}.js", f"evidence/{stage}-args.json"
        action = row["action"]
        if (row["version"] != proof["version"] or row["closed"] is not True or
                row["operation"] != op or row["args"] != arg or action not in results
                or (action == "capture") != (stage == "reopen")):
            issue("INTAKE_STAGE", f"{stage} 版本、关闭状态、动作或证据路径与记录不符")
        keys = ("pcbSaved", "schSaved", "imported")
        if any(row[k] is not data[k] or row[k] is not want
               for k, want in zip(keys, results.get(action, (None,) * 3))):
            issue("INTAKE_STAGE", f"{stage} 保存或导入结果不符")
        script = files[op].decode("utf-8-sig")
        lines = ["".join(line.split()) for line in script.splitlines()]
        calls = ["constschDrc=awaiteda.sch_Drc.check(true,false,true);",
                 "constschStrict=awaiteda.sch_Drc.check(true,false,false);",
                 "constdrc=awaiteda.pcb_Drc.check(true,false,true);",
                 "constpcbStrict=awaiteda.pcb_Drc.check(true,false,false);",
                 "constratlines=awaiteda.pcb_Document.getRatlines({limit:500});"]
        if any(lines.count(call) != 1 for call in calls):
            issue("INTAKE_CALL", f"{op} 未找到成对的严格检查和飞线调用")
        args = loads(files[arg])
        variable = {"action", "plan", "change"} if stage == "save" else {"action"}
        common.append(json.dumps({k: v for k, v in args.items() if k not in variable}, sort_keys=True))
        expected = {"project": "project/project.eprj3", "action": row["action"],
                    "board": data["board"]["uuid"], "pcb": data["active"]["uuid"],
                    "sch": data["info"]["uuid"], "page": data["pageInfo"]["uuid"],
                    "title": data["active"]["name"]}
        if "variant" in data:
            expected.update(revision=data["revision"], variant=data["variant"],
                            schematicIds={s["ref"]: s["id"] for s in data["details"]})
        else:
            expected.update(plan_sha256=_digest(files["plan.json"]), schematic=data["info"]["name"],
                            sheet=data["pageInfo"]["name"], refs=",".join(sorted(c["ref"] for c in data["after"])))
        if row["action"] in ("place", "move"):
            expected["plan"] = plan
        if (any(args.get(k) != v for k, v in expected.items())
                or ("change" in args) != (action == "move")
                or ("plan" in args) != (action in ("place", "move"))):
            issue("INTAKE_ARGS", f"{arg} 的操作参数与回读或计划不一致")
        source = row["input_project"]
        require("project.eprj3" in source and all(_hex(v) for v in source.values()), f"{stage} 输入清单不完整")
        if (source.keys() != row["project"].keys()
                or (stage == "reopen" and source != proof["save"]["project"])
                or (action == "move" and source != proof["parent_project"])):
            issue("INTAKE_PROJECT", f"{stage} 输入工程与上一阶段的输出不符")
    if common[0] != common[1]:
        issue("INTAKE_ARGS", "首存与重开的共同条件、类型或字段集合不一致")


def _consistent(save, rb):
    if save["files"] or save["project"] == rb["project"] or save["ready"] is not True:
        return False
    for key in ("revision", "variant", "boardName", "details", "wires", "detail", "viaCount",
                "outline", "vias", "copper", "stackup", "pageInfo", "boundaries"):
        if save.get(key) != rb.get(key):
            return False
    for key in ("board", "active", "info"):
        if save[key]["uuid"] != rb[key]["uuid"] or save[key]["parentProjectUuid"] != save["project"]:
            return False
    # Saved mil values may carry seven decimals. Reopening rounds to four.
    text = {"x", "y", "width", "height"}
    for key, dims in (("after", {"position"}), ("lines", {"width", "start", "end"}),
                      ("silk", text), ("notes", text), ("orientation", text)):
        a, b = index(save.get(key, []), "id"), index(rb.get(key, []), "id")
        if a.keys() != b.keys():
            return False
        for uid, row in a.items():
            other = b[uid]
            if row.keys() != other.keys() or any(row[k] != other[k] for k in row.keys() - dims):
                return False
            for k in dims:
                left, right = row[k], other[k]
                if k == "position":
                    if left[::3] != right[::3]:
                        return False
                    left, right = left[1:3], right[1:3]
                elif not isinstance(left, list):
                    left, right = [left], [right]
                if len(left) != len(right) or any(abs(x - y) > 0.0000501 for x, y in zip(left, right)):
                    return False
    return True


def _strict(proof, save, rb, issue):
    """Keep native arrays, flags and the raw ratline page even when the result is fail."""
    raw = {}
    for stage, src, anchor in (("save", proof["save"], None), ("reopen", proof["reopen"], None),
                               ("save_readback", save, "save"), ("readback", rb, "reopen")):
        values = {key: src[key] for key in _STRICT}
        if anchor:
            if json.dumps(values, sort_keys=True) == json.dumps(raw[anchor], sort_keys=True):
                continue
            issue("INTAKE_READBACK", f"{anchor} 原始检查与 proof.json 不符，分别保留", stage=stage)
        raw[stage] = values
        for domain, field, verdict in (("SCH", "schDrc", "schStrict"), ("PCB", "drc", "pcbStrict")):
            rows, passed = values[field], values[verdict]
            require(isinstance(rows, list) and type(passed) is bool, f"{stage} {domain} 严格报项格式错误")
            if rows or not passed:
                issue(domain + "_STRICT", f"{stage} {domain} 严检未通过，原报见 raw_drc.{stage}",
                      stage=stage, count=len(rows), strict=passed)
        page = values["ratlines"]
        total, more, items = page["total"], page["hasMore"], page["items"]
        require(isinstance(items, list) and type(total) is int and total >= len(items)
                and type(more) is bool and more == (total > len(items)), f"{stage} 飞线记录不完整")
        if total:
            issue("RATLINES", f"{stage} 有 {total} 条飞线", stage=stage, count=total, truncated=more)
    return raw


def _worklight(files, spec, proof, issue):
    """Verify the same bytes as check --project before using the physical map."""
    from exports import verify_wp
    from wp_contract import PARENTS

    case = proof["case"]
    if (case not in PARENTS or proof["parent"] != PARENTS[case]
            or proof.get("release") is not False or proof.get("synthetic")
            or spec.get("synthetic") or "+synthetic" in proof["version"]):
        issue("INTAKE_PARENT", "原生版次、父版或来源标志与原型序列不符")
    policy = {"assembly": {"non_bom_features": ["J2"]},
              "rules": {"clearance": 0.15, "edge": 0.5}}
    require(spec["profile"] == policy and not spec["options"],
            "本例需按实际双层板、J2 触点和冻结的铜间距与板边条件核验")
    # Keep missing records, mixed files and strict failures distinct. Retain
    # the original stage verdicts even when another measurement is possible.
    payload = {k: v for k, v in files.items() if k != "proof.json"}

    def relay(code, message, **details):
        if code not in ("SCH_STRICT", "PCB_STRICT", "RATLINES") and not code.startswith("INTAKE_"):
            code = "INTAKE_" + code
        issue(code, message, **details)

    receipt = verify_wp(payload, proof, relay)
    require(isinstance(receipt, dict) and receipt.get("判定") in ("不符", "通过"),
            "原生实装核对缺少判定")
    return receipt


def _pcb_details(rows):
    """Count leaves without relabeling a nested DRC category as one error."""
    detail = []

    def visit(row, groups):
        children = row.get("list") if isinstance(row, dict) else None
        if isinstance(children, list) and children:
            for child in children:
                visit(child, groups + [row.get("name")])
        else:
            detail.append(groups)

    for item in rows:
        visit(item, [])
    return {"groups": len(rows), "items": len(detail), "paths": detail}


def _load(path):
    root = path.resolve(strict=True).parent
    native = root / "native"
    spec = loads(path.read_bytes())
    require(spec["schema"] == "inspect-v1" and spec["units"] == "mm" and spec["native"] == "native"
            and isinstance(spec["profile"], dict) and isinstance(spec["options"], dict)
            and _hex(spec["proof_sha256"]), "不支持的检查清单、单位、路径或摘要")
    files = _tree(native)
    proof = loads(files["proof.json"])
    rb, plan = loads(files["readback.json"]), loads(files["plan.json"])
    save = loads(files["evidence/save.json"])
    require(proof["schema"] == "native-v1" and isinstance(proof["version"], str)
            and proof["version"].strip(), "不支持的原生证据格式或版本")
    revision = rb.get("variant", rb["revision"])
    findings = []

    def issue(code, message, **info):
        findings.append(dict(code=code, message=message, **info))

    if (spec["board"] != rb["boardName"] or spec["revision"] != revision
            or proof["case"] != revision):
        issue("INTAKE_ID", "清单、原生证据与重开工程的名称或修订号不一致")
    hashes = _bind(files, spec, proof, rb, issue)
    raw = _strict(proof, save, rb, issue)
    wp = proof["case"] in ("WP", "WPT", "WM", "WD", "WU")
    trigger = proof["case"] in ("AP", "AM", "AD", "AU")
    approval = None
    if trigger:
        from trigger import verify
        approval = verify({k: v for k, v in files.items() if k != "proof.json"}, proof,
                          hashes["proof.json"], issue=issue)
        from trigger_cost import project_coordinates
        try:
            approval["实装坐标"] = project_coordinates(root, proof["case"], files)
        except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
            issue("INTAKE_MACHINE", "实装坐标复核失败", kind=type(exc).__name__)
        if approval["对账判定"] != "通过":
            issue("INTAKE_CHECK", "四层同版证据、实装或七件导出校验失败", details=approval["问题"])
    elif wp:
        old_count = len(findings)
        approval = _worklight(files, spec, proof, issue)
        if approval["判定"] != "通过" and len(findings) == old_count:
            issue("INTAKE_CHECK", "原生工程或七件实导对账未通过", details=approval.get("问题", []))
    else:
        _operations(files, proof, plan, save, rb, issue)
        if not _consistent(save, rb):
            issue("INTAKE_CONTINUITY", "首存与异目录重开未形成同一工程的两个一致会话")
    profile = spec["profile"]
    identity = dict(spec, board=rb["boardName"], revision=revision)
    ctx = dict(root=root, native=native, spec=spec, profile=profile,
               archive=native / "gerber.zip", archive_sha256=hashes["gerber.zip"])
    summary = dict(drc_count=len(raw["reopen"]["drc"]), save_count=len(raw["save"]["drc"]),
                   reopen_count=len(raw["reopen"]["drc"]), save_sch_count=len(raw["save"]["schDrc"]),
                   reopen_sch_count=len(raw["reopen"]["schDrc"]), ratlines=raw["reopen"]["ratlines"]["total"],
                   save_ratlines=raw["save"]["ratlines"]["total"], files=len(files))
    report = dict(summary=summary, findings=findings, revision=revision, release=False,
                  raw_drc=raw, cli_version=proof["version"], proof_sha256=hashes["proof.json"],
                  archive_sha256=hashes["gerber.zip"])
    if wp or trigger:
        report["pcb_detail_counts"] = {stage: _pcb_details(row["drc"]) for stage, row in raw.items()}
        report["assembly_evidence"] = {key: approval[key] for key in
                                       ("判定", "严格判定", "对账判定", "问题", "版次", "差异", "排除", "逐盘", "实装坐标")
                                       if key in approval}
    try:
        resolved, layers = capture(files, loads(files["project/project.eprj3"]), proof, plan, save, rb)
    except LayerError as exc:
        findings.insert(0, exc.issue)
        if exc.exit_code == 2:
            exc.report.update(raw_drc=raw, issues=findings, proof_sha256=hashes["proof.json"])
            raise
        # Keep the original strict results. An ambiguous board cannot enter any geometry stage.
        return ctx, dict(report, status="fail")
    try:
        board = adapt(plan, rb, identity, profile, pcb_bytes=files[resolved.name])
        params = {"approval": approval} if wp or trigger else {}
        report.update(bindings(files, rb, board, issue, **params), layers=layers)
    except (ValueError, TypeError, KeyError, IndexError, ArithmeticError, BadZipFile) as exc:
        if not wp:
            raise
        issue("INTAKE_GEOMETRY", "无法确认双层工程与制造文件的对应关系", reason=str(exc))
        return ctx, dict(report, status="fail", layers=layers)
    ctx["board"] = board
    components = board["components"]
    summary.update(layers=board["layers"], components=len(components), nets=len(board["nets"]),
                   pads=sum(len(c["pads"]) for c in components), tracks=len(board["tracks"]),
                   vias=len(board["vias"]), fitted=sum(c["fit"] for c in components),
                   dnp=sum(c["assembly"] == "dnp" for c in components))
    expected_paste = sum(bool(pad["paste"]) for c in components for pad in c["pads"])
    try:
        screen(files["gerber.zip"], resolved, layers, expected_paste)
    except LayerError as exc:
        findings.insert(0, exc.issue)
    report["status"] = "fail" if findings else "pass"
    json.dumps(report, allow_nan=False)
    return ctx, report


def load(path: Path) -> tuple[dict, dict]:
    """Return an in-memory input and its verdict. Only malformed/unsupported inputs raise."""
    try:
        return _load(Path(path))
    except LayerError:
        raise
    except (KeyError, TypeError, IndexError, AttributeError, ArithmeticError,
            BadZipFile, OSError, ValueError) as exc:
        raise ValueError(f"检查输入不可用（{type(exc).__name__}）{exc}") from exc
