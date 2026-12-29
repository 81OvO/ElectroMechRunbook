"""Run an isolated text-preservation example with the same BOM reader as check."""

import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))

from exports import check_bom


def main(args):
    if len(args) != 1 or args[0] not in {"good", "comma", "lost-zero", "suffix"}:
        print(json.dumps({"错误": "请选择 good、comma、lost-zero 或 suffix"}, ensure_ascii=False))
        return 2
    try:
        expected = json.loads((HERE / "expected.json").read_text(encoding="utf-8"))
        report = check_bom(expected, (HERE / f"{args[0]}.csv").read_bytes())
    except (OSError, ValueError):
        print(json.dumps({"错误": "无法读取样例或预期清单"}, ensure_ascii=False))
        return 2
    report["样例"] = args[0]
    report["范围"] = "仅测试逐位 BOM 文本保真，工程同版及坐标请用 check --project 核验。"
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report["判定"] == "通过" else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main(sys.argv[1:]))
