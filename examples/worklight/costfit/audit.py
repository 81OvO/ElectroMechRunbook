"""补光灯实导复算。退出 0 表示成功复现预期的对账与拦截，实价和实物仍未确认。"""

import argparse
import csv
from decimal import Decimal as D
import json
from pathlib import Path
import subprocess
import sys

from assembly import AUX, HEADS, STATES, assembly, decode, intake, signature, sites_for, unique
from fixture import PITCH, fixtures, match_window, project
from materials import check, materials

HERE = Path(__file__).resolve().parent


def emr(pkg, action, file, expected):
    """仅调离线 plan、fit，核对退出、输出和实际命令所用输入。"""
    check(action in {"plan","fit"}, "不支持此命令")
    raw = file.read_bytes()
    cmd = [sys.executable, "-B", "-X", "utf8", "-S", str(pkg/"emr.py"), action, str(file)]
    proc = subprocess.run(cmd, cwd=pkg, capture_output=True)
    check(proc.returncode == expected and not proc.stderr,
          f"{action} {file.name} 预期退出 {expected}，实得 {proc.returncode}。"
          f"{(proc.stderr or proc.stdout)[:400].decode('utf-8',errors='replace')}")
    check(raw == file.read_bytes(), f"{file.name} 在命令运行期间发生变动")
    result = decode(proc.stdout)
    return decode(raw), result, dict(command=action, input=file.name, input_sha256=signature(raw),
                                     stdout_sha256=signature(proc.stdout), exit=proc.returncode)


def state_audit(state, path, plans, pkg, sites, simulation):
    raw, receipt, trace = intake(path, state)
    report = assembly(raw,receipt,sites)
    report["fixtures"] = fixtures(state,report["pins"])
    actual = report["bom"]
    file = plans / f"{state}.json"
    check(decode(file.read_bytes())["bom"] == actual, f"{state} 实导与计划逐位实装不同，停止核价")
    plan, out, run = emr(pkg,"plan",file,1)
    costs = materials(state,plan,out,actual,sites,simulation,len(report["hand"]))
    return dict(files=trace, plan=run, **report, **costs)


def delta(states):
    """同口径、各自独立从零备料。零差额不表示可复用夹具。"""
    changes = {}
    for a,b,expected in (("WP","WPT",0), ("WPT","WM","24.29"), ("WM","WD","-24.29"),
                         ("WM","WU","-24.29"), ("WD","WU",0)):
        old, new = states[a], states[b]
        label = f"{a}->{b}"
        removed = old["bom"].keys() - new["bom"].keys()
        added = new["bom"].keys() - old["bom"].keys()
        check(removed == (AUX if a=="WM" else set()) and added == (AUX if b=="WM" else set()),
              f"{label} 实装增删不符")
        check(all(old["bom"][r] == new["bom"][r] for r in old["bom"].keys() & new["bom"].keys()),
              f"{label} 原位换料")
        moved = {}
        for ref in sorted(old["placements"].keys() & new["placements"].keys()):
            src, dst = old["placements"][ref], new["placements"][ref]
            offset = [y-x for x,y in zip(src["ref_mm"],dst["ref_mm"])]
            if any(offset):
                moved[ref] = offset
        want = ({"J2":[PITCH,0]} if b=="WM" else
                {r:[D("0.25"),0] for r in ("S1","D3","D4")} if b=="WPT" else {})
        check(moved == want, f"{label} 原点移动不符 {moved}")
        before, after = old["simulated_cny"],new["simulated_cny"]
        diff = {k: after[k]-before[k] for k in ("unit_raw","unit","goods","first","with_board")}
        check(diff["first"] == diff["with_board"] == D(expected), f"{label} 首次增量不符")
        same = {k: old["files"][k]["sha256"] == new["files"][k]["sha256"] for k in HEADS}
        if a in {"WM","WD"}:
            check(all(same[k] for k in ("pnp.csv","mil.csv")), f"{label} 全量坐标原件不同")
            check((same["bom.csv"] and same["default.csv"]) if a=="WD"
                  else (not same["bom.csv"] and not same["default.csv"]),
                  f"{label} 原始逐位或合并 BOM 比对不符")
            check(old["pins"] == new["pins"] and old["hand"] == new["hand"],
                  f"{label} 探针或补焊位置不同")
        if a=="WD":
            check(old["placements"] == new["placements"] and old["smt"] == new["smt"],
                  "撤装两版的全量位置或派装表不符")
        changes[label] = dict(added=sorted(added), removed=sorted(removed),
                              ref_shift_mm=moved, simulated_cny=diff, commercial_delta=None,
                              identical_files=same)
    for old,new in zip(states["WPT"]["pins"],states["WM"]["pins"]):
        check(new["x"]-old["x"] == PITCH and new["y"] == old["y"] and new["net"] == old["net"],
              f"J2.{old['pin']} 未沿 +X 同移一个针距")
    return changes


def windows(states, pkg):
    result = {}
    for label, code in (("old",1),("moved",0)):
        spec, review, run = emr(pkg,"fit",HERE / f"fit-{label}.json",code)
        result[label] = dict(**run, **match_window(label,spec,review))
    projected = {}
    for state, d in states.items():
        old = state in ("WP","WPT")
        check(d["placements"]["J2"]["mid_mm"] == [D("34.08" if old else "36.62"),D(30)],
              f"{state} J2 导出阵心与 fit 输入不一致")
        measured = project(d["pins"],d["placements"]["J2"]["mid_mm"])
        check(measured["windows"]["old"]["fits"] == old and
              measured["windows"]["moved"]["fits"] != old, f"{state} 板回读投影结论不同")
        projected[state] = measured
    return dict(nominal_mm=result, from_pad_readback_mm=projected)


def summary(result):
    rows = {}
    for state, data in result["states"].items():
        sim = data["simulated_cny"]
        supply = data["supply_drill"]
        rows[state] = dict(全量=len(data["placements"]), 实装=len(data["smt"]), 撤装=data["dnp"],
                           补焊=len(data["hand"]), plan退出=data["plan"]["exit"],
                           真实核价=data["commercial"]["status"], 模拟单套=sim["unit"],
                           模拟首次=sim["first"], 模拟含板运=sim["with_board"],
                           失供缺口=supply["lost"]["gap"],
                           模拟同码转店首次=supply["alternate_cny"]["first"],
                           旧针=data["fixtures"]["F_P"]["counts"])
    fit = result.get("fit")
    return dict(范围=result["scope"], 判定=result["status"], 情景="2026-12-29 参考，人民币元，打五装三",
                真实整单金额=None, 预算余量=None, 逐态=rows,
                模拟首次增量={k:v["simulated_cny"]["first"] for k,v in result["changes"].items()},
                壳窗={k:dict(退出=v["exit"],名义边隙毫米=v["gap"]) for k,v in fit["nominal_mm"].items()}
                     if fit else "未启用，逐针核对仍执行",
                限制=result["limits"])


def review(pkg, plans, roots, with_fit=True):
    table = decode((HERE / "positions.json").read_bytes())
    simulation = decode((HERE / "simulation.json").read_bytes())
    states = {s: state_audit(s,roots[s],plans,pkg,sites_for(s,table),simulation) for s in STATES}
    result = dict(scope="同版物料、派装、针位与独立首购情景复算", status="预期对账与拒绝均已复现",
                  release=False, states=states, changes=delta(states),
                  limits="真实报价、可订、预算、厂方机贴和首件未证。旧治具接改版一针落空、四针错网，禁止接电。"
                         "WU 与 WD 同料同坐标，禁膏另查制造层。")
    if with_fit:
        result["fit"] = windows(states,pkg)
    return result


def main():
    arg = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    arg.add_argument("--pkg", type=Path, default=HERE.parents[2], help="含 emr.py 的根目录")
    arg.add_argument("--plans", type=Path, help="费用输入目录，默认 examples/plans")
    arg.add_argument("--native-root", type=Path, help="直接含五个状态子目录的导出根目录")
    arg.add_argument("--native", action="append", default=[], metavar="STATE=PATH",
                     help="单独指定一个实导目录，可重复")
    arg.add_argument("--no-fit", action="store_true", help="关闭壳窗扩展，仍逐针判定")
    arg.add_argument("--detail", action="store_true", help="打印各行量差、派装、针位和费用")
    opts = arg.parse_args()
    pkg = opts.pkg.resolve()
    plans = (opts.plans or pkg/"examples/plans").resolve()
    roots = {s: opts.native_root/s if opts.native_root else pkg/"examples"/s/"native" for s in STATES}
    try:
        for s, value in unique(pair.split("=",1) for pair in opts.native).items():
            check(s in STATES and value.strip(), f"无效实导目录参数 {s}")
            roots[s] = Path(value)
        result = review(pkg,plans,roots,not opts.no_fit)
    except (OSError,KeyError,ValueError,IndexError,TypeError,ArithmeticError,csv.Error) as exc:
        print(json.dumps({"判定":"复算中止", "原因":str(exc)},ensure_ascii=False),file=sys.stderr)
        return 2 if isinstance(exc,OSError) else 1
    print(json.dumps(result if opts.detail else summary(result),indent=2,ensure_ascii=False,
                     default=str,allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
