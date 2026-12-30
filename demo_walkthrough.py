"""工位补光记忆灯 · 从同版工程与制造资料离线重放，不调用编辑器。"""
import argparse
from collections import Counter
import json
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parent
PROJECT = " --project examples/WM/native/project/project.eprj3"
SEVEN = {"Q2.E1", "Q2.E2", "Q2.C", "R8.1", "R8.2", "C7.1", "C7.2"}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def run(command, expected):
    print(f"  python -B -X utf8 {command}", flush=True)
    p = subprocess.run([sys.executable, "-B", "-X", "utf8", *command.split()],
                       cwd=ROOT, capture_output=True, timeout=120)
    print(f"  退出 {p.returncode}，预期 {expected}")
    if p.returncode == 2:
        raise OSError((p.stderr or p.stdout)[-600:].decode("utf-8", "replace"))
    require(p.returncode == expected and not p.stderr,
            (p.stderr or p.stdout)[-600:].decode("utf-8", "replace"))
    return json.loads(p.stdout)


def cost():
    audit = run("-S examples/worklight/costfit/audit.py --no-fit", 0)
    states = audit["逐态"]
    require(audit["真实整单金额"] is None and audit["预算余量"] is None
            and states["WM"]["旧针"] == {"MATCH": 0, "MISS": 1, "WRONG_NET": 4}
            and [states[x]["实装"] for x in ("WPT", "WM", "WU", "WD")] == [20, 23, 20, 20],
            "逐针、核价或装配量不符")
    real = run("emr.py check examples/plans/WM.json" + PROJECT, 1)
    require(real["板图对账"]["判定"] == "通过" and real["含板合计"] is None
            and len(real["用料"]) == 16 and all("仅报价" in r["受阻"] for r in real["用料"]),
            "WM 原始计划应为 16 行仅报价，整单未知")
    print("  打五装三。实装 20 → 23 → 20，WM 实装与图板相符，真实费用与余量未知。")
    for case, expected in [("ready", 0), ("risk", 1)]:
        r = run(f"emr.py check examples/worklight/delivery-{case}.json" + PROJECT, expected)
        d = r["delivery"]
        e = d["expected"]
        require(r["板图对账"]["判定"] == "通过" and d["revision"] == "WM"
                and d["eligible"] == (case == "ready") and d["observed"] is None
                and d["release"] is False and e["qualified"] == "2.85"
                and e["probability_enough"] == "0.99275" and e["total_fen"] == "27951"
                and [i["code"] for i in d["issues"]] == ([] if not expected else ["RISK_SHORT"]),
                "交付情景与预期不符")
        print(f"  模拟投三交二，期望合格 {e['qualified']}，全费 {int(e['total_fen'])/100:.2f} 元，"
              f"交足概率 {float(e['probability_enough']):.3%}，门槛 {d['basis']['min_delivery_bp']/100:g}%，"
              f"{'RISK_SHORT' if expected else '模型通过'}。未实收。")


def changes():
    def guard(case, expected):
        return run(f"emr.py guard examples/guard/{case}.json", expected)
    require(guard("WP-WPT", 0)["summary"]["manual_line_count"] == 1, "缺少模拟手调线")
    for case, reason in [("WPT-conflict", "LOCK_CONFLICT"), ("WPT-drift", "ORIGINAL_TEXT")]:
        r = guard(case, 1)
        require(reason in {i["code"] for i in r["issues"]}, f"未拦截 {reason}")
        print(f"  {reason}，保留原件，回退后再派生。")
    g = guard("WPT-WM", 0)["summary"]
    require(g["retained_locks"] == 16 and g["native_lock_records"] == 28
            and g["manual_line_count"] == 1 and g["rollback_verified"], "缺少手调保护或回退证据")
    print("  J2 右移 2.54 mm，保留 16 组、28 条锁定记录。旧治具一针落空、四针错网，禁止接电。")
    errors = guard("WM-WU", 1)["issues"]
    require({i["pad"] for i in errors if i["code"] == "WP_PASTE"} == SEVEN, "误印位置不符")
    require(not guard("WM-WD", 0)["issues"], "禁印版保护异常")
    for revision, count, residual in [("WU", 82, 7), ("WD", 75, 0)]:
        r = run(f"emr.py inspect examples/{revision}/inspect.json --full", 1)
        a = r["stages"]["assembly"]["summary"]
        require(r["revision"] == revision and a["paste_top_windows"] == count
                and a["dnp_paste_windows"] == residual, "实导顶膏窗或残膏数不符")
        process(r)
        print(f"  {revision} 顶膏 {count} 窗，撤装位残膏 {residual} 窗，阻焊仍受阻。")
    fault = run("-m emrgeo.wp_fault examples/WD/inspect.json", 1)
    require(fault["synthetic"] and fault["source_windows"] == fault["synthetic_windows"] == 75
            and fault["missing"] == ["F1.1"] and fault["unexpected"] == ["Q2.E2"], "等数错印未复现")
    print("  内存调换后仍有 75 窗，漏印 F1.1，误印 Q2.E2。")


def process(report):
    m = report["stages"]["metal"]
    a = report["stages"]["assembly"]["summary"]
    rows = [i for i in report["issues"] if i["code"] == "WP_MASK_RADIAL"]
    require(report["complete"] and report["release"] is False and m["status"] == "warn"
            and m["summary"]["mode"] == "raw" and m["summary"]["opens"] == m["summary"]["shorts"] == 0
            and len(rows) == 4 and all(i["actual_mm"] < i["rule_mm"] == .04 for i in rows)
            and {(i["uid"], i["face"]) for i in rows}
            == {(f"J1.NP{n}", face) for n in (1, 2) for face in ("T", "B")}
            and any(i["code"] == "WP_J1_PROCESS" for i in report["issues"])
            and round(m["summary"]["min_slot_annular_mm"], 3) == .150
            and round(m["summary"]["min_npth_copper_mm"], 4) == .2001
            and round(a["mask_min_via_land_mm"], 3) == .085, "实铜或原始工艺项不符")
    return min(i["actual_mm"] for i in rows)


def current():
    for case, status in [("ready", "pass"), ("open", "fail")]:
        r = run("emr.py inspect examples/WM/inspect.json --full --current "
                f"examples/worklight/current-{case}.json", 1)
        radial = process(r)
        c = r["stages"]["current"]
        faults = [(i["failed"], i["via"], i["over_mA"]) for i in c["issues"]]
        codes = Counter(i["code"] for i in r["issues"])
        require(codes == Counter(WP_J1_PROCESS=1, WP_MASK_RADIAL=4, VIA_OVER=2 if case == "open" else 0)
                and r["stages"]["assembly"]["summary"]["paste_top_windows"] == 82
                and c["status"] == status and c["release"] is False
                and c["evidence"]["common_slot"]["id"] == "J1.SH1"
                and [x["drop_uV"] for x in c["cases"]] == [720, 900, 800]
                and [[b["current_mA"] for b in x["branches"]] for x in c["cases"]] == [[60, 40], [100], [100]]
                and faults == ([] if case == "ready" else [("v3", "v4", 20), ("v4", "v3", 20)]),
                "WM 孔束、分流、单孔超限或原报不符")
        print(f"  WM 复核用时 {r['elapsed_s']} s。J1 定位孔双面四处最小外扩 {radial:.8f} mm < 0.04 mm。")
        print("  槽环约 0.150 mm，零名义余量。定位孔邻铜约 0.2001 mm，C3.2 阻焊至过孔环约 0.085 mm。")
        print(f"  假设孔限 {c['assumptions']['limit_each_mA']:g} mA，v3/v4 正常 60/40 mA，"
              f"任一开路剩 100 mA，{'局部模型通过' if not faults else '两种故障都超 20 mA'}。")
    print("  VBUS 无孔，回流只算 D1.A 双孔，共用 SH1 镀槽开路及整机载流均未证。")


def fit():
    for name, code, gap in [("old", 1, -1.94), ("moved", 0, .60)]:
        row = run(f"emr.py fit examples/worklight/costfit/fit-{name}.json", code)["checks"][0]
        require(row["ref"] == "J2" and row["gap"] == gap and row["board_shift"] == [2.54, 0, 0],
                "J2 名义间隙不符")
        print(f"  检具顶窗名义最小边隙 {gap:.2f} mm，逐针与隔离须另验。")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--no-fit", action="store_true", help="跳过壳窗，保留逐针检查")
    args = parser.parse_args(argv)
    print("方案 A · 只读原型。费用与载流情景均为假设。旧治具禁止接改版通电。")
    try:
        for title, action in [("选料核价与合格交付", cost), ("手调保护与逐盘禁印", changes),
                              ("WM 扣钻实铜与单孔开路", current), ("可选检具窗口", fit)]:
            if action == fit and args.no_fit:
                continue
            print(f"\n【{title}】")
            action()
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError) as error:
        print(f"输入或依赖异常，{error}", file=sys.stderr)
        return 2
    except (ValueError, KeyError, IndexError, TypeError) as error:
        print(f"演示结果与预期不符，{error}", file=sys.stderr)
        return 1
    print("\n预期的核对与拒绝均已复现。实价、工艺受理与首件未证，不放行。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
