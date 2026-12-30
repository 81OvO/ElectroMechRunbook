"""Replay the complete offline trigger-board example in a new output directory."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from time import perf_counter

from trigger import PARENTS, WINDOWS

HERE = Path(__file__).resolve().parent


def expect(ok, message):
    if not ok:
        raise ValueError(message)


def replay(out):
    out = out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    history = []
    def record():
        (out/"commands.json").write_text(json.dumps(history, ensure_ascii=False, indent=2),encoding="utf8")
    def run(label, code, *cmd, geo=False):
        args = ["-B", *( [] if geo else ["-S"]), *cmd]
        start = perf_counter()
        p = subprocess.run([sys.executable,*args], cwd=HERE,capture_output=True)
        (out/(label+".json")).write_bytes(p.stdout)
        if p.stderr:
            (out/(label+".stderr")).write_bytes(p.stderr)
        history.append(dict(label=label,argv=[str(a) for a in args],expected=code,exit=p.returncode,
                            seconds=round(perf_counter()-start,4),sha256=sha256(p.stdout).hexdigest()))
        record()
        expect(p.returncode==code and not p.stderr, f"{label} 实际退出 {p.returncode}，预期 {code}")
        return json.loads(p.stdout)
    cost = run("simulated",0,"trigger_cost.py")
    for case,parent in PARENTS.items():
        bad = int(case=="AU")
        spec = f"examples/{case}/inspect.json"
        plan = f"examples/plans/{case}.json"
        folder = f"examples/{case}/native/project/project.eprj3"
        issue = run("plan-"+case,1,"emr.py","plan",plan)
        expect(issue["费用状态"]=="未通过" and issue["单套净用"]["金额"] is None and issue["本批首次支出"]["金额"] is None,
               case+" 缺价不可计零")
        check = run("check-"+case,1,"emr.py","check",plan,"--project",folder)
        board = check["板图对账"]
        expect(board["判定"]==("不符" if bad else "通过") and board["版次"]==case
               and len(board["派装"])==cost[case]["parts"], case+" 实导对账结果不符")
        inspect = run("inspect-"+case,bad,"emr.py","inspect",spec,"--full",geo=True)
        stages = inspect["stages"]
        expect(inspect["complete"] and stages["metal"]["status"]==stages["signals"]["status"]=="pass"
               and stages["assembly"]["summary"]["dnp_paste_windows"]==bad*4,case+" 丝印、铜或参考地未核完")
        options = ["--plan",out/("plan-"+case+".json"),"--inspect",out/("inspect-"+case+".json")]
        if parent:
            label = parent+"-"+case
            guard = run("guard-"+label,bad,"emr.py","guard","examples/guard/"+label+".json")
            expect(guard["summary"]["unauthorized_locked_changes"]==0,label+" 锁项变化")
            comp = run("compare-"+label,bad,"emr.py","compare",f"examples/{parent}/inspect.json",spec,
                       "--full",geo=True)
            expect(comp["comparable"] and comp["relation"]=="direct",label+" 父版关系不符")
            if case=="AD":
                expect(comp["changes"]["manufacturing"]["paste_removed"]==WINDOWS,"禁印不符")
            options += ["--guard",out/("guard-"+label+".json"),"--compare",out/("compare-"+label+".json")]
        if not bad:
            options += ["--svg","docs/trigger-a.svg"]
        doc = out/(case+".html")
        result = run("report-"+case,1,"emr.py","report",*options,"--output",doc)
        expect(sha256(doc.read_bytes()).hexdigest()==result["html_sha256"] and
               result["局部结论"]["plan"]=="未通过",case+" 汇总不符")
    for key,code in (("conflict","LOCK_CONFLICT"),("fixture","FIXTURE_MISALIGN"),("drift","ORIGINAL_DRIFT")):
        r = run("reject-"+key,1,"emr.py","guard",f"examples/guard/AP-{key}.json")
        expect(code in {v["code"] for v in r["issues"]},key+" 缺少拒收")
    return dict(reproduced=True,commands=len(history),release=False,
                message="已复现缺价、撤装、禁印和拒收结果。四份报告均有费用阻塞。")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path,help="新目录，保留原报和所有退出码")
    try:
        print(json.dumps(replay(parser.parse_args().output),ensure_ascii=False))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(json.dumps(dict(reproduced=False,release=False,error=str(exc)),ensure_ascii=False))
        sys.exit(2)

