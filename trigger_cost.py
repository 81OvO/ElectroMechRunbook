"""Local, fictional RMB example for new purchases. Never combines with real offers."""
import json
from pathlib import Path
from collections import Counter

from exports import _parse_table, _report, _sha, _json, _Mismatch
from trigger import fitted, PARTS, PARENTS, receipt

# SKU -> store, minimum, purchase multiple, first price in fen, break qty, next price.
SIMULATION = {
    "C14663": ("H",20,10,6,20,4), "C19702": ("H",5,5,23,10,17),
    "C23140": ("H",10,10,4,20,3), "C25804": ("H",20,10,3,20,2),
    "C21190": ("H",20,10,3,20,2), "C2286": ("H",5,5,12,10,10),
    "C7836": ("S",1,1,105,10,87), "C436349": ("S",5,5,92,20,73)
}


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def project_coordinates(folder, case, files):
    try:
        return _coordinates(folder, case, files)
    except _Mismatch as exc:
        raise ValueError(str(exc)) from exc


def _coordinates(folder, case, files):
    manifest = _json((folder/"assembly.json").read_bytes())
    fit = fitted(case)
    _require(manifest["case"]==case and manifest["release"] is False
             and manifest["raw_as_fitted"]=="reject" and manifest["populated"]==sorted(fit)
             and manifest["bom_sha256"]==_sha(files["bom.csv"]), "实装坐标选择依据不符")
    results={}
    for name,leaf in (("pnp.csv","machine.csv"),("mil.csv","machine-mil.csv")):
        raw = files[name]
        parts = _parse_table(name,raw,_report())
        lines = raw[2:].decode("utf-16-le").splitlines(keepends=True)
        take = [v["行"] for k,v in parts.items() if k in fit]
        data = (folder/leaf).read_bytes()
        _require(len(lines)==22 and len(parts)==manifest["raw_count"]==21 and len(take)==len(fit)
                 and b"\xff\xfe"+"".join(lines[i-1] for i in [1,*take]).encode("utf-16-le")==data,
                 leaf+" 未逐行保留实装坐标")
        results[leaf]=dict(source=name,source_sha256=_sha(raw),retained_lines=take,
                           sha256=_sha(data),excluded=sorted(parts.keys()-fit.keys()))
    _require(results==manifest["placements"], "装配派生清单与实件不符")
    return results


def simulate(case, base=None):
    base = base or Path(__file__).resolve().parent/"examples"
    folder = base/case
    native = folder/"native"
    proof = (native/"proof.json").read_bytes()
    _require(case in PARENTS and _sha(proof)==receipt(case)["proof"], "不是登记的四层案例")
    files = {k:(native/k).read_bytes() for k in ("bom.csv","pnp.csv","mil.csv")}
    _require(all(_json(proof)["files"][k]==_sha(v) for k,v in files.items()),"BOM 或坐标实件变化")
    rows = _parse_table("bom.csv",files["bom.csv"],_report(),wp=True)
    _require({r:v["Manufacturer Part"] for r,v in rows.items()}==fitted(case)
             and all(PARTS[r][0]==v["EMR_CandidateSKU"] for r,v in rows.items()),"实装或精确型号不符")
    placements = project_coordinates(folder,case,files)
    grouped = Counter(v["EMR_CandidateSKU"] for v in rows.values())
    shops, lines = set(), {}
    for sku,n in grouped.items():
        shop,moq,step,p1,at,p2 = SIMULATION[sku]
        shops.add(shop)
        order = (max(n*3+1,moq)+step-1)//step*step
        price = p2 if order>=at else p1
        lines[sku]=dict(store=shop,moq=moq,step=step,tiers=[[1,p1],[at,p2]],per_board=n,
                        refs=sorted(r for r,v in rows.items() if v["EMR_CandidateSKU"]==sku),
                        spare=1,order=order,price=price,net=price*n,cash=price*order,
                        leftover=order-3*n,leftover_value=price*(order-3*n))
    net, cash, rest = (sum(t[k] for t in lines.values()) for k in ("net","cash","leftover_value"))
    _require(net*3+rest==cash, "净用与余料对账失败")
    assembly = 4500+12*len(rows)*3
    shipping = sum({"H":600,"S":800}[s] for s in shops)
    first = cash+9000+assembly+shipping+1000+12000
    return dict(case=case,simulation=True,release=False,currency="CNY",unit="fen",boards=5,assemblies=3,
                parts=len(rows),sku_count=len(lines),net_per_assembly=net,components=cash,leftover_value=rest,
                assembly=assembly,components_shipping=shipping,board_shipping=1000,board_cost=9000,jig=12000,
                first_payment=first,budget_remaining=None,lines=lines,placements=placements,
                source_bom_sha256=_sha(files["bom.csv"]),
                scope="假设人民币分，每种备一件，各态独立全购并配新治具。不含返工与实测。AU 多四窗，仅对照同 BOM。")


def all_cases():
    result = {c:simulate(c) for c in PARENTS}
    for case,parent in PARENTS.items():
        result[case]["delta_vs_parent"] = {
            k:result[case][k]-result[parent][k] for k in ("net_per_assembly","first_payment")} if parent else None
    return result


if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(all_cases(), ensure_ascii=False, indent=2))

