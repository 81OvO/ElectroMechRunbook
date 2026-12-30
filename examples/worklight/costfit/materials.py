"""逐位归并，核实价阻塞，另算独立首购模拟。所有模拟金额单位为元。"""

from collections import defaultdict
from decimal import Decimal as D, ROUND_HALF_UP
from hashlib import sha256
import json


def check(condition, message):
    if not condition:
        raise ValueError(message)


def cents(amount):
    return D(amount).quantize(D("0.01"), rounding=ROUND_HALF_UP)


def estimate(bom, sites, data, joints, scenario="base", *, alternate=False, unavailable=()):
    """按完整 MPN 归并，先计全批备损，再凑起订和倍数。无实点抵扣。"""
    i = data["scenario"].index(scenario)
    rate = {k: D(v[i]) for k, v in data["rates"].items()}
    groups = defaultdict(list)
    for ref, mpn in sorted(bom.items()):
        check(mpn == sites[ref]["mpn"] and sites[ref]["fit"], f"{ref} 实装或料号不同")
        groups[mpn].append(ref)
    lines, charges = {}, {}
    fx = rate["usd_to_cny"]
    for mpn, refs in groups.items():
        keys = {sites[r]["sku"] for r in refs}
        check(len(keys) == 1, f"{mpn} 同料多货号，须先确定渠道")
        sku = keys.pop()
        if sku == "C94098" and alternate:
            sku = "M-Q"
        offer = data["usd"][sku]
        check(offer["mpn"] == mpn, f"{sku} 非同一订货码")
        demand = len(refs) * 3
        spare = (demand * data["spare_percent"] + 99) // 100
        gap = demand + spare
        moq, step = offer["moq"], offer["step"]
        check(min(moq, step) > 0, f"{sku} 起订或销售步长无效")
        buy = ((max(gap, moq) + step - 1) // step) * step
        if sku in unavailable:
            return dict(blocked="source_unavailable", sku=sku, mpn=mpn, refs=refs,
                        demand=demand, spare=spare, gap=gap, buy=buy,
                        unit=None, goods=None, first=None, with_board=None)
        tier = max(int(k) for k in offer["tiers"] if int(k) <= buy)
        usd = D(offer["tiers"][str(tier)])
        check(usd.is_finite() and usd > 0, f"{sku} 无有效模拟价")
        line = cents(usd * fx * buy)
        lines[sku] = dict(mpn=mpn, refs=refs, store=offer["store"], demand=demand,
                          spare=spare, gap=gap, moq=moq, step=step, buy=buy,
                          excess=buy-gap, tier=tier, usd=usd, unit_raw=usd*fx*len(refs),
                          goods=line)
    stores = {r["store"] for r in lines.values()}
    freight = {s: rate["freight_" + s] for s in sorted(stores)}
    goods = sum(r["goods"] for r in lines.values())
    unit_raw = sum(r["unit_raw"] for r in lines.values())
    charges.update(fees=cents(goods * rate["fees_pct_on_goods"] / 100),
                   smt=cents(len(bom) * 3 * rate["smt_per_placement"]),
                   shell=cents(joints * 3 * rate["shell_joint"]),
                   setup=rate["setup"], stencil=rate["paste_stencil"],
                   supply=3 * rate["consumables_each"], test=3 * rate["test_each"],
                   fixture=rate["fixture"])
    first = cents(goods + sum(freight.values()) + sum(charges.values()))
    pcb = rate["pcb_lot"] - rate["pcb_coupon"] + rate["pcb_freight"]
    with_board = first + pcb
    extra = rate["external_5v"] + rate["external_cable"]
    counts = {k: sum(r[k] for r in lines.values()) for k in ("demand","spare","buy","excess")}
    return dict(boards=5, assemblies=3, placements=len(bom), kinds=len(lines),
                **counts, unit=cents(unit_raw), unit_raw=unit_raw, goods=goods,
                freight=freight, charges=charges, first=first, pcb=pcb,
                with_board=with_board, kit_unit=cents(unit_raw + extra),
                kit_with_board=cents(with_board + 3 * extra + rate["external_freight"]),
                lines=lines)


def check_plan(state, plan, report, bom, sites, data, base):
    """只认领与逐位实装完全相同的计划。核对每行 MOQ、档位、缺价和备损。"""
    date = data["as_of"]
    check(date == "2026-12-29" and plan["as_of"] == report["核价日"] == date, "核价日不同")
    check(state == plan["revision"] == report["版本"], "费用版次与实件不同")
    check(plan["schema"] == "plan-v2" and plan["bom"] == bom, "计划与逐位实装 BOM 不同")
    # 除已核版次和来源说明，逐键固定这组练习的所有输入，避免更换备损、料号或保护要求。
    terms = {k: v for k, v in plan.items() if k not in ("revision","source")}
    data_hash = sha256(json.dumps(terms, sort_keys=True, ensure_ascii=False,
                                  separators=(",",":")).encode()).hexdigest()
    digest = ("3ad7a30e94476ff0a16e0473f760a1b2d3fe8d4958acd02ed0439d0c5dce1239" if state == "WM"
              else "8470cef05ca51475bbb03502a89dd4835b38baaa1494dd9247cbbb6eeac5df02")
    check(data_hash == digest and plan["source"] == report["费用依据"], "费用练习输入或来源不符")
    check(plan["boards"] == report["打板片数"] == 5 and
          plan["assemblies"] == report["实装套数"] == 3, "核价批量不同")
    check(plan["process"] == report["装配工艺"] == "顶面机贴，J1 外壳另补焊四脚", "工艺不同")
    check(report["命令"] == "plan" and report["费用状态"] == report["检查结果"] == "未通过",
          "应因供货、价格和故障实证缺失而受阻")
    check(all(report[k] is None for k in ("货款合计","含板合计","运费合计","工装等费用","装配费","板费")),
          "商业费用未证，金额应留空")
    for field in ("单套净用", "本批首次支出"):
        measure = report[field]
        check(all(measure[k] is None for k in ("金额","限额","余量")) and measure["判定"] == "待核",
              f"{field} 真实数值未核，限额和预算余量未给")
    check(len(report["用料"]) == len(base["lines"]) == 16 and
          set(plan["parts"]) == set(plan["requirements"]) == set(bom.values()),
          "应按实装归并为 16 行")
    check({r["渠道货号"] for r in report["用料"]} == set(base["lines"]), "渠道货号有缺、重或串版")
    for row in report["用料"]:
        sku = row["渠道货号"]
        line, offer = base["lines"][sku], data["usd"][sku]
        mpn = line["mpn"]
        check({ref: sites[ref]["mpn"] for ref in line["refs"]} ==
              {ref: mpn for ref in row["位号"]}, f"{sku} 料号不符")
        req = plan["requirements"][mpn]
        check(req["locked"] is False and req["footprint"] == sites[line["refs"][0]]["land"],
              f"{sku} 封装或锁料状态不符")
        part = plan["parts"][mpn]
        check(part["fault_ok"] is None and not part["stock"] and len(part["offers"]) == 1,
              f"{sku} 保护、实点或渠道假设已变")
        tiers = [[k, None] for k in sorted(int(t) for t in offer["tiers"])]
        check(part["offers"][0]["tiers"] == tiers, f"{sku} 真实阶梯或价格已变")
        expected = {"料号": mpn, "位号": line["refs"], "每套件数": len(line["refs"]),
                    "本批需用": line["demand"], "整批备损": line["spare"], "缺口": line["gap"],
                    "起订": line["moq"], "整包件数": line["step"], "需购": line["buy"],
                    "新购余料": line["excess"], "档位起点": line["tier"], "供货状态": "quote",
                    "店铺": offer["store"], "报价日": date, "取用库存": 0, "每套板外件数": 0,
                    "单价": None, "原报单价": None, "货款": None, "可供": None, "交期天数": None}
        for key, value in expected.items():
            check(row[key] == value, f"{sku} {key} 应为 {value}，实得 {row[key]}")
        check({"仅报价","本档单价待核"} <= set(row["受阻"]) and
              any(mpn in s and "故障工况未通过" in s for s in report["阻塞"]),
              f"{sku} 受阻依据缺失")
    return dict(status="blocked", orderable=False, as_of=date, boards=5, assemblies=3,
                verified_total=None, budget=None, budget_margin=None, unit=None, first=None,
                delta=None, verified_quote_date=None, quote_only_rows=len(report["用料"]),
                issue_count=len(report["阻塞"]))


def materials(state, plan, report, bom, sites, data, joints):
    check(joints == 4 and data["spare_percent"] == 10, "补焊数或备损假设不同")
    scenarios = {name: estimate(bom, sites, data, joints, name) for name in ("low","base","high")}
    base = scenarios["base"]
    blocked = check_plan(state, plan, report, bom, sites, data, base)
    double = state == "WM"
    keys = ("placements","demand","spare","buy","excess","unit_raw","goods","first","with_board")
    wanted = ([23,69,17,641,555,D("32.25240"),D("151.60"),D("253.87"),D("276.87")]
              if double else [20,60,16,638,562,D("24.88320"),D("129.61"),D("229.58"),D("252.58")])
    check([base[k] for k in keys] == wanted, f"{state} 基准模拟复算不符")
    check([scenarios[s]["with_board"] for s in ("low","high")] ==
          ([D("209.51"),D("426.12")] if double else [D("187.76"),D("397.65")]),
          f"{state} 高低费率复算不符")
    lost = estimate(bom, sites, data, joints, unavailable={"C94098"})
    backup = estimate(bom, sites, data, joints, alternate=True, unavailable={"C94098"})
    both = estimate(bom, sites, data, joints, alternate=True, unavailable={"C94098","M-Q"})
    for failure in (lost, both):
        check(failure["blocked"] == "source_unavailable" and failure["gap"] == (7 if double else 4)
              and all(failure[k] is None for k in ("unit","goods","first","with_board")),
              "失供后未撤销原价")
    check(backup["first"] == (D("284.73") if double else D("264.36")), "同码跨店运费或费用不同")
    limits = {k: {f: scenarios[k][f] for f in ("unit","first","with_board")} for k in ("low","high")}
    alternate = {k: backup[k] for k in ("unit","first","with_board","freight","goods","charges")}
    alternate.update(row=backup["lines"]["M-Q"], delta=backup["first"] - base["first"])
    return dict(commercial=blocked, simulated_cny=base, sensitivity_cny=limits,
                supply_drill=dict(lost=lost, alternate_cny=alternate, both_lost=both))
