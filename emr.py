"""以 UTF-8 JSON 报告计划费用和可选的嘉立创 EDA 板图对账。"""

import argparse
import json
from pathlib import Path
import re
import sys

from cost import estimate


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(f"命令参数错误，{message}")


def _args(argv):
    parser = _Parser(description="估算本批费用，或再按板上位号核对完整料号。", allow_abbrev=False)
    commands = parser.add_subparsers(dest="action", required=True)
    plan = commands.add_parser("plan", help="用候选清单估算费用", allow_abbrev=False)
    check = commands.add_parser("check", help="核价并核对同版原生板图", allow_abbrev=False)
    for sub in (plan, check):
        sub.add_argument("input", type=Path, help="费用计划 JSON")
    check.add_argument("--pcb", type=Path, required=True, help="原生 .epcb2 文件")
    check.add_argument("--cli", help="嘉立创 EDA 专业版 CLI 程序")
    return parser.parse_args(argv)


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


def main(argv=None) -> int:
    try:
        args = _args(argv)
        data = json.loads(args.input.read_text(encoding="utf-8-sig"), object_pairs_hook=_object,
                          parse_float=_invalid_number, parse_constant=_invalid_number)
        report = estimate(data)
        ok = report["费用状态"] == "通过"
        board = None
        if args.action == "check":
            board = _reconcile(data["bom"], args.pcb, args.cli)
            ok = ok and board["判定"] == "通过"
        output = {
            "命令": args.action, "检查结果": "通过" if ok else "未通过",
            "范围": "仅核输入费用与所选对账项，不构成打样或制造放行建议。",
            "板图对账": board, **report,
        }
        code = 0 if ok else 1
    except (OSError, ValueError, ImportError, RecursionError) as exc:
        output = {"检查结果": "错误", "原因": str(exc)}
        code = 2
    print(json.dumps(output, indent=2, ensure_ascii=False))
    return code


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    raise SystemExit(main())
