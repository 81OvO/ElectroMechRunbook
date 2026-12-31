"""以 UTF-8 JSON 报告费用、原生工程变动和制造文件检查。"""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
from zipfile import BadZipFile


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(f"命令参数错误，{message}")


def _supply_parser(parser):
    from importlib import import_module

    commands = parser.add_subparsers(dest="supply_action", required=True)
    for action in ("import", "suggest", "live", "alternatives"):
        name = "supply_" + action
        if not Path(__file__).with_name(name + ".py").is_file():
            commands.add_parser(action, allow_abbrev=False, help="缺少模块 " + name)
            continue
        module = import_module(name)
        module.add_parser(commands)
        commands.choices[action].set_defaults(supply_run=module.run)


def _args(argv):
    parser = _Parser(description="先用 doctor --no-eda 自检，再分项检查。report 汇总已保存的 JSON。", allow_abbrev=False)
    parser.add_argument("--version", action="version", version="%(prog)s 0.8.0")
    commands = parser.add_subparsers(dest="action", required=True)
    demo = commands.add_parser("demo", allow_abbrev=False, help="离线复算样板，生成总览和双面工作台")
    demo.add_argument("--case", choices=("beam", "all"), default="beam", help="默认 beam，all 追加 A、B、Rev")
    demo.add_argument("--out", type=Path, default=Path("demo-out"), help="新目录或空目录")
    demo.add_argument("--with-faults", action="store_true", help="注入耐压与缺货故障，预期退出 1")
    for name in ("build", "revise"):
        build = commands.add_parser(name, allow_abbrev=False, help="编译蓝图或保护性改版，默认离线")
        build.add_argument("input", type=Path)
        if name == "revise":
            build.add_argument("--spec", type=Path, required=True)
        build.add_argument("--out", type=Path, required=True)
        mode = build.add_mutually_exclusive_group()
        mode.add_argument("--dry-run", action="store_true")
        mode.add_argument("--run-eda", action="store_true")
    supply = commands.add_parser("supply", help="导入国内核价、筛选常用料或查询供货", allow_abbrev=False,
                                  description="默认国内，国际查询须显式选择。导入仅接收国内人民币核价。")
    if argv is None:
        argv = sys.argv[1:]
    if argv and argv[0] == "supply":
        _supply_parser(supply)
    doctor = commands.add_parser("doctor", help="检查运行环境和命令依赖", allow_abbrev=False)
    mode = doctor.add_mutually_exclusive_group()
    mode.add_argument("--no-eda", action="store_true", help="跳过专业版 CLI 探测")
    mode.add_argument("--cli", help="指定可信的专业版 CLI 可执行文件，仅运行 --help")
    report = commands.add_parser("report", help="汇总已保存的命令输出为离线 HTML", allow_abbrev=False)
    for name in ("plan", "guard", "inspect", "compare", "fit", "circuit", "mech"):
        report.add_argument("--" + name, metavar="JSON", type=Path, action="append",
                            help=f"{name} 的标准输出，非输入清单。至少选一类")
    report.add_argument("--svg", type=Path, action="append", help="静态同尺度图，可重复")
    report.add_argument("--interactive", action="store_true", help="生成离线交互工作台")
    for option, info in (("before", "母版制造目录"), ("after", "改版或当前制造目录"),
                         ("markers", "补充定位 JSON"), ("pricing", "批量试算 JSON")):
        report.add_argument("--" + option, type=Path, action="append", help="仅交互模式，" + info)
    report.add_argument("--output", required=True, type=Path, action="append", metavar="HTML",
                        help="新建 .html 文件，已有文件不覆盖")
    plan = commands.add_parser("plan", help="用候选清单估算费用，含板预算须另核", allow_abbrev=False,
                               description="内建限额只核单套净用、本批首次支出。含板合计及外部约束须另核。")
    plan.add_argument("--estimate", action="store_true", help="按导入的国内报价估算材料费，不放行采购或打样")
    plan.add_argument("--sets", type=int, action="append", metavar="N", help="仅配合 --estimate 试算比较草案的套数")
    check = commands.add_parser("check", help="核价并核对同版原生板图", allow_abbrev=False)
    for sub in (plan, check):
        sub.add_argument("input", type=Path, help="费用计划 JSON，plan-v2 可附 delivery-v1")
    circuit = commands.add_parser("circuit", help="核对原理图网表与实装 BOM", allow_abbrev=False)
    circuit.add_argument("input", type=Path, help="JLCEDA.net、Protel2.net 或 .eprj3 单页原理图工程")
    circuit.add_argument("--max-decoupling-mm", type=float, default=5.0, help="去耦中心距离参考值，默认 5 mm")
    circuit.add_argument("--bom", type=Path, help="实装 BOM CSV 或 TSV，单页工程可省略")
    check.add_argument("--circuit", type=Path, help="附加电路检查，配合 --bom 使用")
    check.add_argument("--bom", type=Path, help="电路检查所用 BOM")
    check.add_argument("--mech", type=Path, metavar="ENC", help="配合 --project 核对参数化外壳")
    mech = commands.add_parser("mech", help="离线复核板壳开孔、限高与螺柱", allow_abbrev=False)
    mech.add_argument("input", type=Path, help="布局提取物 JSON、单板 .eprj3 或 .epcb2")
    mech.add_argument("--enclosure", required=True, type=Path, help="参数化外壳 JSON")
    mech.add_argument("--svg", type=Path, help="新建俯视与剖面 .svg")
    source = check.add_mutually_exclusive_group(required=True)
    source.add_argument("--pcb", type=Path, help="用专业版 CLI 校验 .epcb2 文件")
    source.add_argument("--project", type=Path, help="离线核对 .eprj3 工程及同版导出")
    check.add_argument("--cli", help="配合 --pcb 指定嘉立创 EDA 专业版 CLI 程序")
    for name, desc in (("guard", "复核原工程、锁定项和手工调整"),
                       ("fit", "检查开孔、顶盖和孔柱配合"),
                       ("inspect", "复核同版工程与制造文件"),
                       ("compare", "按相同口径检查并比较两个版本")):
        sub = commands.add_parser(name, help=desc, allow_abbrev=False)
        sub.add_argument("input", type=Path, help="输入清单 JSON 或通用工程/制造包")
        if name == "guard":
            sub.add_argument("other", type=Path, nargs="?", help="子工程或制造包")
            sub.add_argument("--locks", type=Path, action="append", help="通用锁定规范 JSON")
        if name == "compare":
            sub.add_argument("other", type=Path, help="改版后的输入清单 JSON")
        if name in ("inspect", "compare"):
            sub.add_argument("--full", action="store_true", help="包含完整的阶段测量明细")
        if name == "inspect":
            sub.add_argument("--current", metavar="JSON", type=Path, action="append",
                             help="配合 --full 核对本版并联孔束及逐孔开路工况")
    try:
        args = parser.parse_args(argv)
    except ValueError:
        # argparse 会回显无效参数，供货命令只给出用法入口。
        if argv and argv[0] == "supply":
            raise ValueError("supply 参数错误，请查 supply --help 及相应子命令帮助") from None
        raise
    if args.action == "plan" and args.sets is not None:
        if not args.estimate or len(args.sets) != 1 or not 0 < args.sets[0] < 10**18:
            parser.error("--sets 须配合 --estimate，且仅填一次正整数套数（最多 18 位）")
        args.sets = args.sets[0]
    if args.action == "doctor" and args.cli is not None and not args.cli.strip():
        parser.error("--cli 不能为空")
    if args.action == "check" and (args.circuit is None) != (args.bom is None):
        parser.error("--circuit 和 --bom 须成对提供")
    if args.action == "check" and args.project is not None and args.cli is not None:
        parser.error("--project 离线核对，不使用 --cli")
    if args.action == "check" and args.mech and not args.project:
        parser.error("--mech 需配合 --project")
    if args.action == "inspect" and args.current is not None:
        if not args.full or len(args.current) != 1:
            parser.error("--current 只能提供一次，且须配合 inspect --full")
        args.current = args.current[0]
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


def _nonfinite(value):
    raise ValueError(f"数值必须有限，请检查 {value}")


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
    from cost import estimate

    data = json.loads(args.input.read_text(encoding="utf-8-sig"), object_pairs_hook=_object,
                      parse_float=_invalid_number, parse_constant=_invalid_number)
    if args.action == "plan" and args.estimate:
        from supply_estimate import summarize
        return summarize(data, args.sets)
    if isinstance(data, dict) and data.get("schema") == "plan-v2":
        from planner import evaluate
        try:
            report = evaluate(data)
        except ValueError as exc:
            if "delivery" not in data:
                raise
            from delivery import input_digest
            reason = str(exc) or type(exc).__name__
            return {
                "命令": args.action, "检查结果": "错误", "原因": reason,
                "delivery": {
                    "status": "unknown", "eligible": False, "release": False,
                    "revision": data.get("revision"), "input_sha256": input_digest(data),
                    "issues": [{"code": "INPUT_ERROR", "path": "$", "message": reason}],
                },
            }, 2
    else:
        report = estimate(data)
    ok = report["费用状态"] == "通过"
    board = None
    extra = {}
    if args.action == "check":
        if args.circuit:
            from circuit import run
            extra["circuit"] = run(args.circuit, args.bom)
            ok = ok and extra["circuit"]["status"] != "error"
        if args.project is not None:
            from exports import reconcile
            board = reconcile(data["bom"], args.project)
            # Preserve a wrong revision even when the selected board also has
            # a stencil or strict-check failure. Several variants share a BOM.
            if board["判定"] == "通过" or board.get("版次"):
                board["计划版次"] = data["revision"]
                if board.get("版次") != data["revision"]:
                    board["判定"] = "不符"
                    board.setdefault("问题", []).append("费用计划版次与所选原生工程版次不符")
        else:
            board = _reconcile(data["bom"], args.pcb, args.cli)
        ok = ok and board["判定"] == "通过"
        if args.mech:
            from mech import run
            try:
                extra["mech"] = run(args.project, args.mech)
                ok = ok and extra["mech"]["status"] != "error"
            except (OSError, ValueError, RecursionError, ArithmeticError) as exc:
                return {"命令": "check", "检查结果": "错误", "原因": str(exc),
                        "板图对账": board, **extra, **report}, 2
    label = "警告" if any(r["status"] == "warn" for r in extra.values()) else "通过"
    return {
        "命令": args.action, "检查结果": label if ok else "未通过", **extra,
        "范围": "仅核输入费用与所选对账项，不构成打样或制造放行建议。",
        "板图对账": board, **report,
    }, 0 if ok else 1


def _with_current(args):
    from decimal import Decimal
    from time import perf_counter

    import current
    from emrgeo.evidence import loads
    from emrgeo.review import _run

    # Dispatch only on the manifest. A sidecar cannot switch a real board to a
    # synthetic fixture. Each reader validates its own schema and snapshot.
    start = perf_counter()
    manifest = loads(args.input.read_bytes())
    if isinstance(manifest, dict) and manifest.get("schema") == "current-fixture-v1":
        result, ctx = current.fixture(args.input)
    else:
        result, ctx = _run(args.input, full=True)
    digest = error = None
    try:
        raw = args.current.read_bytes()
        digest = sha256(raw).hexdigest()
        data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_object,
                          parse_float=Decimal, parse_constant=_nonfinite)
        stage = current.evaluate(data, ctx, result)
    except (OSError, ValueError, RecursionError, ArithmeticError) as exc:
        # An invalid sidecar must not hide the original strict or geometry findings.
        error = str(exc) or type(exc).__name__
        stage = {
            "status": "unknown", "release": False, "revision": result["revision"],
            "issues": [{"code": "INPUT_ERROR", "path": "--current", "message": error}],
        }
        if result.get("synthetic"):
            stage.update(synthetic=True, native_verified=False, scope=result["scope"])
    stage["input_sha256"] = digest
    result["stages"]["current"] = stage
    result["issues"] = [*result.get("issues", []), *stage["issues"]]
    result["elapsed_s"] = round(perf_counter() - start, 6)
    if stage["status"] == "fail":
        result["status"] = "fail"
    elif stage["status"] == "unknown":
        result["complete"] = False
        if result["status"] != "fail":
            result["status"] = "unknown"
    elif stage["status"] != "pass":
        raise ValueError("current 返回的检查状态无效")
    if error is not None:
        return {**result, "命令": "inspect", "检查结果": "错误", "原因": error}, 2
    return _verdict(args.action, result)


def _review(args):
    if args.action in ("inspect", "compare", "guard"):
        if args.action == "guard" and (args.other or args.locks):
            if not args.other or len(args.locks or ()) != 1:
                raise ValueError("guard PARENT CHILD 需要一个 --locks JSON")
            args.locks = args.locks[0]
        if (args.input.is_dir() or args.input.suffix.lower() in (".zip", ".eprj3", ".epcb2")
                or args.action == "guard" and args.other):
            if args.action == "guard" and not args.other:
                raise ValueError("通用 guard 需要子工程和 --locks JSON")
            if args.action == "inspect" and args.current:
                raise ValueError("--current 需要登记的原版清单")
            from emrgeo.general import review
            return _verdict(args.action, review(args))
    if args.action == "guard":
        from guard import run
        result = run(args.input)
    elif args.action == "fit":
        from fit import run
        result = run(args.input)
    elif args.action == "inspect" and args.current is not None:
        return _with_current(args)
    else:
        from emrgeo.review import compare, inspect
        result = (inspect(args.input, full=args.full) if args.action == "inspect"
                  else compare(args.input, args.other, full=args.full))
    return _verdict(args.action, result)


def _verdict(action, result):
    labels = {"pass": "通过", "warn": "警告", "fail": "未通过", "unknown": "未核完"}
    status = result["status"]
    if status not in labels:
        raise ValueError(f"{action} 返回的检查状态无效")
    return {**result, "命令": action, "检查结果": labels[status]}, int(status not in ("pass", "warn"))


def _dispatch(args):
    if args.action == "demo":
        import offline_demo
        return offline_demo.run(args)
    if args.action in ("build", "revise"):
        from blueprint import execute
        return execute(args)
    if args.action == "supply":
        if not hasattr(args, "supply_run"):
            raise ValueError("供货模块缺失，请检查安装")
        if args.supply_action == "live" and not hasattr(args, "market"):
            raise ValueError("旧版查询模块未区分市场，已在本机停止，请用国内快照导入")
        result = args.supply_run(args)
        if not isinstance(result, dict):
            raise ValueError("供货模块返回格式错误")
        return result, 0
    if args.action == "doctor":
        import doctor
        return doctor.run(args)
    if args.action == "mech":
        from mech import run, report_svg
        result = run(args.input, args.enclosure)
        if args.svg:
            if args.svg.suffix.lower() != ".svg":
                raise ValueError("--svg 需要新的 .svg 文件")
            image = report_svg(result).encode("utf-8")
            with args.svg.open("xb") as stream:
                stream.write(image)
        return result, int(result["status"] == "error")
    if args.action == "circuit":
        from circuit import run
        result = run(args.input, args.bom, args.max_decoupling_mm)
        return result, int(result["status"] == "error")
    if args.action == "report":
        import report
        return report.run(args)

    from layers import LayerError
    try:
        return _cost(args) if args.action in ("plan", "check") else _review(args)
    except LayerError as exc:
        return exc.report, exc.exit_code


def main(argv=None) -> int:
    try:
        args = _args(argv)
        output, code = _dispatch(args)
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
