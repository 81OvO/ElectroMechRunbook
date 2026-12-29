"""以 UTF-8 JSON 报告费用、原生工程变动和制造文件检查。"""

import argparse
import json
from pathlib import Path
import re
import sys
from zipfile import BadZipFile

from cost import estimate


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(f"命令参数错误，{message}")


def _args(argv):
    parser = _Parser(description="估算费用、核对工程和复查制造文件。", allow_abbrev=False)
    parser.add_argument("--version", action="version", version="%(prog)s 0.2.0")
    commands = parser.add_subparsers(dest="action", required=True)
    plan = commands.add_parser("plan", help="用候选清单估算费用", allow_abbrev=False)
    check = commands.add_parser("check", help="核价并核对同版原生板图", allow_abbrev=False)
    for sub in (plan, check):
        sub.add_argument("input", type=Path, help="费用计划 JSON")
    source = check.add_mutually_exclusive_group(required=True)
    source.add_argument("--pcb", type=Path, help="用专业版 CLI 校验 .epcb2 文件")
    source.add_argument("--project", type=Path, help="离线核对 .eprj3 工程及同版导出")
    check.add_argument("--cli", help="配合 --pcb 指定嘉立创 EDA 专业版 CLI 程序")
    for name, desc in (("guard", "复核原工程、锁定项和手工调整"),
                       ("fit", "检查开孔、顶盖和孔柱配合"),
                       ("inspect", "复核同版工程与制造文件"),
                       ("compare", "按相同口径检查并比较两个版本")):
        sub = commands.add_parser(name, help=desc, allow_abbrev=False)
        sub.add_argument("input", type=Path, help="输入清单 JSON")
        if name == "compare":
            sub.add_argument("other", type=Path, help="改版后的输入清单 JSON")
        if name in ("inspect", "compare"):
            sub.add_argument("--full", action="store_true", help="包含完整的阶段测量明细")
    args = parser.parse_args(argv)
    if args.action == "check" and args.project is not None and args.cli is not None:
        parser.error("--project 离线核对，不使用 --cli")
    return args


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"JSON 键重复，{key}")
        result[key] = value
    return result


def _invalid_number(value):
    raise ValueError(f"只接受整数，请检查数值 {value}")


def _reconcile(bom, path, cli):
    # plan 无需安装 EDA，也不导入板文件适配器。
    from eda import read_board

    evidence = read_board(path, cli)
    if not isinstance(evidence, dict):
        raise ValueError("板图读取结果格式错误")
    parts = evidence.get("parts")
    digest = evidence.get("sha256")
    version = evidence.get("cli_version")
    if (not isinstance(parts, dict)
            or not all(isinstance(s, str) and s.strip() for pair in parts.items() for s in pair)
            or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", digest)
            or not isinstance(version, str) or not version.strip()):
        raise ValueError("板图证据缺少有效的位号、料号、SHA-256 或 CLI 版本")
    differences = []
    for ref in sorted(bom.keys() | parts.keys()):
        if ref not in bom:
            problem = "板上多出"
        elif ref not in parts:
            problem = "板上缺少"
        elif bom[ref] != parts[ref]:
            problem = "料号不同"
        else:
            continue
        differences.append({"位号": ref, "问题": problem, "计划": bom.get(ref), "板上": parts.get(ref)})
    return {
        "判定": "不符" if differences else "通过",
        "CLI版本": version, "板图SHA256": digest, "板上件数": len(parts), "差异": differences,
    }


def _cost(args):
    data = json.loads(args.input.read_text(encoding="utf-8-sig"), object_pairs_hook=_object,
                      parse_float=_invalid_number, parse_constant=_invalid_number)
    if isinstance(data, dict) and data.get("schema") == "plan-v2":
        from planner import evaluate
        report = evaluate(data)
    else:
        report = estimate(data)
    ok = report["费用状态"] == "通过"
    board = None
    if args.action == "check":
        if args.project is not None:
            from exports import reconcile
            board = reconcile(data["bom"], args.project)
            # Moving an interface can leave the fitted BOM byte-for-byte identical.
            if board["判定"] == "通过":
                board["计划版次"] = data["revision"]
                if board.get("版次") != data["revision"]:
                    board["判定"] = "不符"
                    board.setdefault("问题", []).append("费用计划版次与所选原生工程版次不符")
        else:
            board = _reconcile(data["bom"], args.pcb, args.cli)
        ok = ok and board["判定"] == "通过"
    return {
        "命令": args.action, "检查结果": "通过" if ok else "未通过",
        "范围": "仅核输入费用与所选对账项，不构成打样或制造放行建议。",
        "板图对账": board, **report,
    }, 0 if ok else 1


def _review(args):
    if args.action == "guard":
        from guard import run
        result = run(args.input)
    elif args.action == "fit":
        from fit import run
        result = run(args.input)
    else:
        from emrgeo.review import compare, inspect
        result = (inspect(args.input, full=args.full) if args.action == "inspect"
                  else compare(args.input, args.other, full=args.full))
    labels = {"pass": "通过", "warn": "警告", "fail": "未通过", "unknown": "未核完"}
    status = result["status"]
    if status not in labels:
        raise ValueError(f"{args.action} 返回的检查状态无效")
    return {**result, "命令": args.action, "检查结果": labels[status]}, int(status not in ("pass", "warn"))


def main(argv=None) -> int:
    try:
        args = _args(argv)
        output, code = _cost(args) if args.action in ("plan", "check") else _review(args)
        text = json.dumps(output, indent=2, ensure_ascii=False, allow_nan=False)
    except (OSError, ValueError, ImportError, RecursionError, BadZipFile,
            TypeError, KeyError, IndexError, ArithmeticError) as exc:
        text = json.dumps({"检查结果": "错误", "原因": str(exc) or type(exc).__name__}, ensure_ascii=False)
        code = 2
    print(text)
    return code


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    raise SystemExit(main())
