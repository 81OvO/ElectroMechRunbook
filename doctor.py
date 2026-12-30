"""Offline environment checks. No editor sessions or project access."""

from importlib import import_module
import locale
import os
import re
import sys
from time import perf_counter


_CORE = {
    "plan": ("cost.estimate", "planner.evaluate", "delivery.assess"),
    "check": ("cost.estimate", "eda.read_board", "exports.reconcile"),
    "guard": ("guard.run", "layers.read_layer", "wp_guard.compare"),
    "fit": ("fit.run",),
    "report": ("report.run",),
}
_PIN = {"numpy": "2.3.5", "shapely": "2.2.0"}


def _encoding():
    page = console = None
    if os.name == "nt":
        import ctypes
        page = ctypes.windll.kernel32.GetACP()
        console = ctypes.windll.kernel32.GetConsoleOutputCP() or None
    return {
        "system_code_page": page, "console_output_cp": console,
        "preferred": locale.getpreferredencoding(False),
        "utf8_mode": bool(sys.flags.utf8_mode), "stdout": sys.stdout.encoding,
        "提示": "无控制台时代码页可为空。程序输出无 BOM UTF-8，管道也应按 UTF-8 读写。",
    }


def _core():
    checks = {}
    for name, targets in _CORE.items():
        missing = []
        for target in targets:
            module, attribute = target.split(".")
            try:
                if not callable(getattr(import_module(module), attribute)):
                    missing.append(target)
            except Exception as exc:
                missing.append(f"{target} ({type(exc).__name__})")
        checks[name] = {"status": "fail" if missing else "pass", "missing": missing}
    return checks


def _geometry():
    packages = {}
    for name, expected in _PIN.items():
        try:
            version = import_module(name).__version__
            if not isinstance(version, str) or not version.strip():
                raise ValueError
            packages[name] = {"version": version, "reference": expected}
        except Exception as exc:
            packages[name] = {"version": None, "error": type(exc).__name__, "reference": expected}
    try:
        from emrgeo.review import _engines
        _engines()
        available = all(item["version"] for item in packages.values())
    except Exception:
        available = False
    matches = all(item["version"] == item["reference"] for item in packages.values())
    return {
        "status": "pass" if available and matches else "warn",
        "available": available, "packages": packages,
        "提示": ("inspect、compare 模块可加载。" if available and matches else
               "检查当前解释器和 -S 选项，按 requirements-geometry.txt 核对 NumPy、Shapely。"
               "未加载或版本偏离复现组合，仍可使用标准库命令。"),
    }


def _eda(args):
    if args.no_eda:
        return {"status": "skipped", "version": None, "提示": "未探测专业版 CLI。"}
    cli = args.cli or ("lceda-pro.exe" if os.name == "nt" else "lceda-pro")
    try:
        from eda import _run
        text = _run(cli, "--help")
        match = re.match(r"JLCEDA Pro (\d+\.\d+\.\d+(?:\.[a-zA-Z0-9]+)?)(?:\r?\n|$)", text)
        if match:
            return {"status": "pass", "version": match[1],
                    "提示": "仅核 --help 版本，未核工程兼容性或重开。"}
    except (ImportError, OSError, ValueError):
        pass
    return {"status": "fail", "version": None,
            "提示": "无法读取 JLCEDA Pro 版本。请核 PATH 或用 --cli 指定可信程序。仅离线检查可用 --no-eda。"}


def run(args):
    start = perf_counter()
    supported = sys.version_info >= (3, 10)
    core = _core()
    geometry = _geometry()
    eda = _eda(args)
    blocked = not supported or eda["status"] == "fail" or any(
        item["missing"] for item in core.values())
    result = "未通过" if blocked else "警告" if geometry["status"] == "warn" else "通过"
    return {
        "命令": "doctor", "检查结果": result, "release": False,
        "python": {"version": sys.version.split()[0], "supported": supported,
                   "提示": "基础命令需要 Python 3.10 以上，推荐 3.12。"},
        "encoding": _encoding(), "core": core, "geometry": geometry, "eda": eda,
        "范围": "核心命令只核入口可导入。若缺件，请重新解压完整包，避免混用不同版脚本。",
        "elapsed_s": round(perf_counter() - start, 6),
    }, int(blocked)
