"""固定实装清单的选料与费用比较。只使用输入快照及同包的费用基础函数。"""

from collections import defaultdict
from datetime import date
from itertools import product
from math import prod

from cost import _fields, _group_parts, _label, _mapping, _measure, _number, _tier, _total


class ShippingChannelError(ValueError):
    """只输出固定修复指引，不回显用户输入的渠道。"""

    def __init__(self):
        super().__init__("运费表含未列出的渠道。shipping_fen 只填现有 offers 中的店名 store。"
                         "全部报价为空时先用 {}，导入后再据实补运费，未知保留 null。")


def _day(value, name):
    try:
        if date.fromisoformat(_label(value, name)).isoformat() == value:
            return value
    except ValueError:
        pass
    raise ValueError(f"{name} 应为有效的 YYYY-MM-DD 日期")


def _distinct(items, name):
    seen = set()
    for item in items:
        key = _label(item, name).casefold()
        if key in seen:
            raise ValueError(f"{name} 重复或大小写有歧义，{item}")
        seen.add(key)


def _names(items, name):
    if not isinstance(items, list):
        raise ValueError(f"{name} 应为数组")
    _distinct(items, name)
    return items


def _flag(value, name, nullable=False):
    if type(value) is not bool and not (nullable and value is None):
        raise ValueError(f"{name} 应为布尔值")
    return value


def _validate(data):
    _fields(data, "计划", (
        "schema", "revision", "as_of", "source", "boards", "assemblies", "process",
        "max_lead_days", "bom", "extras", "requirements", "parts", "shipping_fen",
        "assembly_fen", "tooling_fen", "board_fen", "pullups",
    ), ("baseline", "limits", "suggested", "imbalance", "delivery"))
    if data["schema"] != "plan-v2":
        raise ValueError("只接受 plan-v2")
    for key in ("revision", "source", "process"):
        _label(data[key], key)
    _day(data["as_of"], "as_of")
    if _number(data["assemblies"], "assemblies", 1) > _number(data["boards"], "boards", 1):
        raise ValueError("实装套数超过打板片数")
    _number(data["max_lead_days"], "max_lead_days")
    for key in ("assembly_fen", "tooling_fen", "board_fen"):
        _number(data[key], key, nullable=True)
    if data.get("imbalance") is not None:
        _label(data["imbalance"], "imbalance")
    for key in ("limits", "suggested", "baseline"):
        obj = data.get(key)
        if obj is None:
            continue
        if key == "baseline":
            _fields(obj, key, ("revision", "unit_fen", "first_fen"))
            _label(obj["revision"], "baseline.revision")
        else:
            _fields(obj, key, (), ("unit_fen", "first_fen"))
        for field in ("unit_fen", "first_fen"):
            _number(obj.get(field), f"{key}.{field}", nullable=key != "baseline")

    groups = _group_parts(data["bom"], data["extras"])
    _distinct(data["bom"], "位号")
    requirements = _mapping(data["requirements"], "requirements")
    if requirements.keys() != groups.keys():
        raise ValueError("requirements 须逐一覆盖实装和板外料号")
    parts = _mapping(data["parts"], "parts")
    _distinct(parts, "完整料号")
    expected = set(groups)
    for code, req in requirements.items():
        _fields(req, code, ("function", "pins", "footprint", "protection", "locked",
                             "alternatives", "bounds"))
        for name in ("function", "pins", "footprint"):
            _label(req[name], name)
        _names(req["protection"], "所需保护")
        _flag(req["locked"], "locked")
        others = _names(req["alternatives"], "alternatives")
        if code in others:
            raise ValueError(f"{code} 在备选中重复")
        expected.update(others)
        for key, spec in _mapping(req["bounds"], "bounds").items():
            _label(key, "极限规格")
            _fields(spec, key, ("kind", "limit", "allowance"))
            if spec["kind"] not in ("min", "max"):
                raise ValueError(f"{key} 应指定 min 或 max")
            _number(spec["limit"], key)
            _number(spec["allowance"], key)
    if expected != parts.keys():
        raise ValueError("parts 须与所需料号和备选一一对应")

    shops = _mapping(data["shipping_fen"], "shipping_fen")
    for store, fee in shops.items():
        _number(fee, store, nullable=True)
    stores, lots, skus = set(), [], set()
    for code, part in parts.items():
        if code.upper() in ("DNP", "DNI", "DNL"):
            raise ValueError("料号不能是不装占位符")
        _fields(part, code, ("function", "pins", "footprint", "protection", "fault_ok",
                             "process", "ratings", "spare", "stock", "stock_fen", "offers"))
        for name in ("function", "pins", "footprint", "process"):
            _label(part[name], name)
        _names(part["protection"], "具备保护")
        _flag(part["fault_ok"], "fault_ok", nullable=True)
        for key, val in _mapping(part["ratings"], "ratings").items():
            _number(val, _label(key, "规格名"), nullable=True)
        _number(part["spare"], "spare")
        _number(part["stock_fen"], "stock_fen", 1, nullable=True)
        if not isinstance(part["stock"], list) or not isinstance(part["offers"], list):
            raise ValueError(f"{code} 的 stock 和 offers 应为数组")
        for lot in part["stock"]:
            _fields(lot, code, ("lot", "state", "qty", "reserved", "loss", "process"))
            lots.append(_label(lot["lot"], "lot"))
            _label(lot["process"], "process")
            if lot["state"] not in ("counted", "pending", "received", "unfit"):
                raise ValueError(f"{code} 库存状态不支持")
            if (_number(lot["reserved"], "reserved") + _number(lot["loss"], "loss")
                    > _number(lot["qty"], "qty")):
                raise ValueError(f"{code} 预留及已损超过库存")
        for offer in part["offers"]:
            _fields(offer, code, ("store", "source", "sku", "package", "state", "quoted_on",
                                  "valid_until", "available", "lead_days", "moq", "pack", "tiers"),
                    ("reference",))
            for name in ("store", "source", "sku", "package"):
                _label(offer[name], name)
            if offer["state"] not in ("orderable", "accepted", "quote", "sample", "out"):
                raise ValueError(f"{code} 供货状态不支持")
            store = offer["store"]
            stores.add(store)
            key = store, offer["sku"].casefold()
            if key in skus:
                raise ValueError(f"{store} 渠道货号重复")
            skus.add(key)
            if _day(offer["quoted_on"], "quoted_on") > _day(offer["valid_until"], "valid_until"):
                raise ValueError(f"{code} 报价日期晚于有效期")
            _number(offer["lead_days"], "lead_days", nullable=True)
            _number(offer["available"], "available", nullable=True)
            moq = _number(offer["moq"], "moq", 1)
            pack = _number(offer["pack"], "pack", 1)
            _tier(offer["tiers"], ((moq + pack - 1) // pack) * pack, code)
            if "reference" in offer:
                from supply_import import validate_reference
                validate_reference(code, offer)
    _distinct(lots, "库存批号")
    _distinct(stores, "店名")
    if shops.keys() - stores:
        raise ShippingChannelError()
    return groups


def _pullups(data):
    # 两根线采用同一侧的上拉，空对象表示不应用这条接口约束。
    lines = _mapping(data["pullups"], "pullups")
    if not lines:
        return []
    if set(lines) != {"SCL", "SDA"}:
        raise ValueError("须同时列 SCL 和 SDA")
    problems = []
    for line, cfg in lines.items():
        _fields(cfg, line, ("host", "ref", "mpn"))
        ref = _label(cfg["ref"], "上拉位号")
        mpn = _label(cfg["mpn"], "上拉料号")
        host = _flag(cfg["host"], line, nullable=True)
        if host is None:
            problems.append(f"{line} 主控上拉待核")
        elif host == (ref in data["bom"]):
            problems.append(f"{line} 上拉重复或缺失")
        if ref in data["bom"] and data["bom"][ref] != mpn:
            problems.append(f"{line} {ref} 上拉料号不符")
    _distinct([c["ref"] for c in lines.values()], "上拉位号")
    if lines["SCL"]["host"] != lines["SDA"]["host"]:
        problems.append("两线主控上拉条件不一致")
    return problems


def _screen(code, candidate, req, part, process):
    problems = []
    if req["locked"] and candidate != code:
        problems.append("违反指定料号锁定")
    for field, reason in (("function", "功能或接口不符"), ("pins", "脚位不符，转改版"),
                          ("footprint", "焊盘不符，转改版")):
        if part[field] != req[field]:
            problems.append(reason)
    if part["process"] != process:
        problems.append("工艺不符")
    if part["fault_ok"] is not True:
        problems.append("故障工况未通过")
    missing = sorted(set(req["protection"]) - set(part["protection"]))
    if missing:
        problems.append(f"缺少独立保护 {missing}")
    checks = {}
    for key, bound in req["bounds"].items():
        value = part["ratings"].get(key)
        limit = bound["limit"]
        allowance = bound["allowance"]
        worst = margin = None
        if value is None:
            problems.append(f"{key} 缺规格")
        else:
            direction = 1 if bound["kind"] == "max" else -1
            worst = value + direction * allowance
            margin = direction * (limit - worst)
            if margin < 0:
                problems.append(f"{key} 越限，余量 {margin}")
        checks[key] = {"规格": value, "方向": bound["kind"], "限值": limit,
                       "附加量": allowance, "最坏值": worst, "余量": margin}
    return {"原料号": code, "候选": candidate, "极限对照": checks, "淘汰原因": problems}

def _quotes(code, refs, extra, data):
    part = data["parts"][code]
    per_set = len(refs) + extra
    demand = per_set * data["assemblies"]
    lots = []
    for lot in part["stock"]:
        fits = lot["state"] == "counted" and lot["process"] == data["process"]
        available = lot["qty"] - lot["reserved"] - lot["loss"] if fits else 0
        lots.append({**lot, "可用": available})
    stock = sum(lot["可用"] for lot in lots)
    used = min(stock, demand + part["spare"])
    gap = demand + part["spare"] - used
    line = {"料号": code, "位号": sorted(refs), "每套板外件数": extra, "每套件数": per_set,
            "本批需用": demand, "整批备损": part["spare"], "库存批次": lots,
            "可用库存": stock, "取用库存": used, "可用结余": stock - used, "缺口": gap}
    if not gap:
        price = part["stock_fen"]
        yield {**line, "供货状态": "stock", "店铺": None, "需购": 0, "单价": price, "货款": 0,
               "新购余料": 0, "新购净用金额": 0,
               "单套净用": per_set * price if price is not None else None,
               "受阻": [] if price is not None else ["库存估值待核"]}
        return
    if not part["offers"]:
        yield {**line, "供货状态": None, "店铺": None, "需购": None, "单价": None, "货款": None,
               "新购余料": None, "新购净用金额": None, "单套净用": None, "受阻": ["无供货渠道"]}
        return
    states = {"out": "缺货", "quote": "仅报价", "sample": "仅询样"}
    for offer in part["offers"]:
        moq, pack = offer["moq"], offer["pack"]
        buy = (max(gap, moq) + pack - 1) // pack * pack
        tier, quote = _tier(offer["tiers"], buy, code)
        reasons = []
        if offer["state"] in states:
            reasons.append(states[offer["state"]])
        if not offer["quoted_on"] <= data["as_of"] <= offer["valid_until"]:
            reasons.append("核价日不在报价有效期")
        if quote is None:
            reasons.append("本档单价待核")
        if offer["available"] is None or offer["available"] < buy:
            reasons.append(f"整包需购 {buy} 件，可供量不足或待核")
        if offer["lead_days"] is None or offer["lead_days"] > data["max_lead_days"]:
            reasons.append("交期待核或过长")
        price = None if reasons else quote
        yield {**line, "供货状态": offer["state"], "店铺": offer["store"],
               "渠道货号": offer["sku"], "包装": offer["package"], "依据": offer["source"],
               "报价日": offer["quoted_on"], "有效至": offer["valid_until"],
               "可供": offer["available"], "交期天数": offer["lead_days"], "起订": moq,
               "整包件数": pack, "需购": buy, "新购余料": buy - gap, "档位起点": tier,
               "原报单价": quote, "单价": price, "受阻": reasons,
               "新购净用金额": gap * price if price is not None else None,
               "单套净用": per_set * price if price is not None else None,
               "货款": buy * price if price is not None else None}


def _batch(data, lines, caps, base):
    groups = defaultdict(list)
    pending = []
    for row in lines:
        if row["店铺"] is not None:
            groups[row["店铺"]].append(row["货款"])
        refs = ",".join(row["位号"]) or "板外件"
        pending.extend(f"{refs} {row['料号']} {reason}" for reason in row["受阻"])
    shops = {}
    for store, amounts in groups.items():
        fee = data["shipping_fen"].get(store)
        if fee is None:
            pending.append(f"{store} 运费待核")
        goods = _total(amounts)
        shops[store] = {"货款": goods, "运费": fee, "含运合计": _total([goods, fee])}

    assembly, tooling, board = data["assembly_fen"], data["tooling_fen"], data["board_fen"]
    for key, value in (("装配费", assembly), ("工装等费用", tooling), ("板费", board)):
        if value is None:
            pending.append(f"{key}待核")
    costs = [row["货款"] for row in lines]
    fees = [shop["运费"] for shop in shops.values()]
    unit = _measure([row["单套净用"] for row in lines], caps.get("unit_fen"), base.get("unit_fen"))
    first = _measure(costs + fees + [assembly, tooling], caps.get("first_fen"), base.get("first_fen"))
    over = [f"{key}超限" for key, measure in (("单套净用", unit), ("本批首次支出", first))
            if measure["判定"] == "超限"]
    return {"单套净用": unit, "本批首次支出": first, "待核": pending, "超限": over,
            "分店": shops, "货款合计": _total(costs), "运费合计": _total(fees),
            "含板合计": _total([first["金额"], board]), "用料": list(lines)}


def _rank(report):
    # 无预算时仍比价。候选均受阻时保留一组尽可能完整的明细供诊断。
    return (bool(report["待核"]), bool(report["超限"]), len(report["待核"]),
            report["本批首次支出"]["已知小计"], report["单套净用"]["已知小计"],
            len(report["分店"]))


def _merge(groups, choices, extras):
    by_code = defaultdict(list)
    by_extra = defaultdict(int)
    for original, candidate in zip(groups, choices):
        by_code[candidate].extend(groups[original])
        by_extra[candidate] += extras.get(original, 0)
    return by_code, by_extra


def _compare(data, groups, screen, caps, base, interface):
    # 只在原实装组合上给出费用结论。不同料号的候选只列为重新核对 BOM 的依据。
    records = []
    best = None
    routes = []
    rejected = {}
    for code in groups:
        options = [code]
        req = data["requirements"][code]
        for candidate in [code, *req["alternatives"]]:
            row = _screen(code, candidate, req, data["parts"][candidate], data["process"])
            row["位号"] = sorted(groups[code])
            row["每套板外件数"] = data["extras"].get(code, 0)
            screen.append(row)
            if candidate == code:
                rejected[code] = [f"{code} {reason}" for reason in row["淘汰原因"]]
            elif not row["淘汰原因"]:
                options.append(candidate)
        routes.append(options)
    # 每种同码归并分配至少要试算一次，全量比较超限则拒绝。
    if prod(map(len, routes)) > 4096:
        raise ValueError("候选分配超过 4096 组，请预筛选")
    work = 0
    for choices in product(*routes):
        changed = {code: alt for code, alt in zip(groups, choices) if code != alt}
        unfit = interface + [reason for code in groups if code not in changed for reason in rejected[code]]
        for line, cfg in data["pullups"].items():
            if cfg["ref"] in data["bom"] and cfg["mpn"] in changed:
                unfit.append(f"{line} 指定上拉料号不可替换")
        merged, extras = _merge(groups, choices, data["extras"])
        quotes = [list(_quotes(code, refs, extras[code], data)) for code, refs in merged.items()]
        count = prod(map(len, quotes))
        work += count * len(merged)
        if work > 50000 or len(records) + count > 4096:
            raise ValueError("渠道组合超过 4096 组或归并条目累计超过 50000，请预筛选")
        for lines in product(*quotes):
            result = _batch(data, lines, caps, base)
            blocked = result["待核"] + result["超限"]
            summary = {
                "替换": changed, "渠道": {r["料号"]: r["店铺"] for r in lines},
                "渠道货号": {r["料号"]: r.get("渠道货号") for r in lines},
                "货款": result["货款合计"], "运费": result["运费合计"],
                "单套净用": result["单套净用"]["金额"], "本批首次支出": result["本批首次支出"]["金额"],
                "约束受阻": unfit, "费用受阻": blocked,
            }
            records.append(summary)
            if not changed:
                if best is None or _rank(result) < _rank(best):
                    best = result
    hard = [reason for reasons in rejected.values() for reason in reasons]
    return best, records, hard


def evaluate(data: dict) -> dict:
    """核对并比较一个 plan-v2 快照。输入错误抛出 ValueError，不修改原清单。"""
    groups = _validate(data)
    interface = _pullups(data)
    caps = data.get("limits") or {}
    base = data.get("baseline") or {}
    screen = []
    best, records, hard = _compare(data, groups, screen, caps, base, interface)
    unit = best["单套净用"]["金额"]
    first = best["本批首次支出"]["金额"]
    notes = []
    for row in records:
        cost = row["本批首次支出"]
        row["相对选中渠道增支"] = cost - first if cost is not None and first is not None else None
    if unit:
        major = max(best["用料"], key=lambda item: item["单套净用"])
        share = (major["单套净用"] * 10000 + unit // 2) // unit
        notes.append(f"{major['料号']} 占净用 {share // 100}.{share % 100:02d}%，复核用途与替代代价")
    if data.get("imbalance"):
        hard.append(f"成本失衡待解决，{data['imbalance']}")
    delivery = None
    if "delivery" in data:
        from delivery import assess

        delivery = assess(data, first)
        if delivery["issues"]:
            # 一份附表只核这一版实装。缺交时保留比价明细，不给出改料候选。
            codes = dict.fromkeys(issue["code"] for issue in delivery["issues"])
            reason = "交付受阻，" + "、".join(codes)
            hard.append(reason)
            for row in records:
                row["费用受阻"].append(reason)
    alternatives = sorted(
        (r for r in records if r["替换"] and not r["约束受阻"] and not r["费用受阻"]),
        key=lambda r: (r["本批首次支出"], r["单套净用"]),
    )
    suggestion = alternatives[0] if alternatives else None
    if unit is not None and first is not None:
        for alt in alternatives:
            if (alt["单套净用"] <= unit and alt["本批首次支出"] <= first
                    and (alt["单套净用"] < unit or alt["本批首次支出"] < first)):
                hard.append(f"同约束备选单套少 {unit - alt['单套净用']} 分，"
                            f"本批少 {first - alt['本批首次支出']} 分，须复核额外收益及改版代价")
                suggestion = alt
                break
    for key, label in (("unit_fen", "单套限额"), ("first_fen", "首次支出限额")):
        if caps.get(key) is None:
            best["待核"].append(f"{label}未设，仅比较")
            notes.append(f"缺少 limits.{key}（{label}，单位为分）。两项限额须分别核对，"
                         "即使另一项通过，费用仍受阻。请核实预算，未知时保留未设。")
    blockers = interface + hard + best["待核"] + best["超限"]
    report = {
        "费用状态": "未通过" if blockers else "通过", "阻塞": blockers, "版本": data["revision"],
        "金额单位": "人民币分", "核价日": data["as_of"], "费用依据": data["source"],
        "打板片数": data["boards"], "实装套数": data["assemblies"], "装配工艺": data["process"],
        "基线版本": base.get("revision"), "内部建议额": data.get("suggested"),
        "装配费": data["assembly_fen"], "工装等费用": data["tooling_fen"], "板费": data["board_fen"],
        **best, "成本提示": notes, "选料对照": screen, "方案比较": records,
        "改料复核候选": suggestion,
        "说明": "仅核输入假设。换料须另存方案、复核实装与图板。本报告不授权采购、打样、生产或上电。",
    }
    if delivery is not None:
        report["delivery"] = {**delivery, "eligible": not blockers}
    return report
