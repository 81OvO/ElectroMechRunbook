"""单一实装变体的费用估算。所有金额均为整数分。"""

from collections import defaultdict
from datetime import date
import re


def _mapping(value, name):
    if not isinstance(value, dict):
        raise ValueError(f"{name} 应为对象")
    return value


def _fields(value, name, required, optional=()):
    _mapping(value, name)
    missing = set(required) - value.keys()
    unknown = value.keys() - set(required) - set(optional)
    if missing:
        raise ValueError(f"{name} 缺少字段 {sorted(missing)}")
    if unknown:
        raise ValueError(f"{name} 不支持字段 {sorted(unknown)}")


def _label(value, name):
    if not isinstance(value, str) or not value or value != value.strip() or not value.isprintable():
        raise ValueError(f"{name} 须为非空文本，无首尾空白或控制字符")
    return value


def _number(value, name, minimum=0, nullable=False):
    if value is None and nullable:
        return None
    if type(value) is not int or value < minimum:
        raise ValueError(f"{name} 须为不小于 {minimum} 的整数")
    return value


def _part(value):
    code = _label(value, "完整料号")
    if code.upper() in {"DNP", "DNI", "DNL"}:
        raise ValueError("只支持全部装配的单一变体，请勿使用不装占位符")
    return code


def _group_parts(bom, extras):
    refs = defaultdict(list)
    if not _mapping(bom, "bom"):
        raise ValueError("bom 不能为空")
    for ref, code in bom.items():
        if not re.fullmatch(r"[A-Za-z]+[0-9]+", _label(ref, "位号")):
            raise ValueError(f"{ref} 并非单个位号，请按字母加数字逐项填写")
        refs[_part(code)].append(ref)
    for code, qty in _mapping(extras, "extras").items():
        _number(qty, f"extras.{code}", 1)
        refs.setdefault(_part(code), [])
    return refs


def _tier(tiers, qty, code):
    if not isinstance(tiers, list) or not tiers:
        raise ValueError(f"{code} 需要非空 tiers 数组")
    previous = 0
    selected = None
    for pair in tiers:
        if not isinstance(pair, list) or len(pair) != 2:
            raise ValueError(f"{code} 每档应为 [起始件数, 单价分]")
        start = _number(pair[0], f"{code} 阶梯起点", previous + 1)
        price = _number(pair[1], f"{code} 单价", 1, nullable=True)
        if start <= qty:
            selected = start, price
        previous = start
    if selected is None:
        raise ValueError(f"{code} 的价目表未覆盖选价数量 {qty}")
    return selected


def _line(code, refs, extra, n, offer, pending):
    _fields(offer, code, ("store", "source", "stock", "reserved", "available", "moq", "pack", "tiers"))
    store = _label(offer["store"], f"{code}.store")
    source = _label(offer["source"], f"{code}.source")
    stock = _number(offer["stock"], f"{code}.stock")
    reserved = _number(offer["reserved"], f"{code}.reserved")
    if reserved > stock:
        raise ValueError(f"{code} 预留超过实点数量")
    available = _number(offer["available"], f"{code}.available", nullable=True)
    moq = _number(offer["moq"], f"{code}.moq", 1)
    pack = _number(offer["pack"], f"{code}.pack", 1)

    per_set = len(refs) + extra
    need = per_set * n
    used = min(need, stock - reserved)
    gap = need - used
    # 库存够用时不下单，仍按最小合法补购量估值。
    basis = (max(gap, moq) + pack - 1) // pack * pack
    buy = basis if gap else 0
    start, price = _tier(offer["tiers"], basis, code)
    if price is None:
        pending.append(f"{code} 缺少本档单价")
    if buy and available is None:
        pending.append(f"{code} 可供量待核，需购 {buy} 件")
    elif buy and available < buy:
        pending.append(f"{code} 需购 {buy} 件，仅可供 {available} 件")
    amount = 0
    if buy:
        amount = buy * price if price is not None and available is not None and available >= buy else None
    return {
        "料号": code, "位号": sorted(refs), "每套板外件数": extra, "每套件数": per_set,
        "本批需用": need, "实点": stock, "预留": reserved, "取用库存": used, "缺口": gap,
        "起订": moq, "整包件数": pack, "需购": buy, "新购余料": buy - gap,
        "店铺": store, "依据": source, "可供": available,
        "选价件数": basis, "档位起点": start, "单价": price,
        "单套净用": per_set * price if price is not None else None, "货款": amount,
    }


def _total(items):
    return None if None in items else sum(items)


def _measure(items, cap, base):
    total = _total(items)
    known = sum(item for item in items if item is not None)
    if cap is not None and known > cap:
        status = "超限"
    elif total is None or cap is None:
        status = "待核"
    else:
        status = "通过"
    result = {
        "金额": total, "已知小计": known, "限额": cap,
        "余量": cap - total if cap is not None and total is not None else None,
        "判定": status,
    }
    if base is not None:
        result["基线金额"] = base
        result["相对基线增量"] = total - base if total is not None else None
    return result


def estimate(plan: dict) -> dict:
    """按输入快照核价，不联网，不修改输入。"""
    _fields(plan, "计划", ("revision", "as_of", "source", "boards", "assemblies", "bom",
                           "extras", "offers", "shipping_fen", "assembly_fen", "board_fen"),
            ("limits", "baseline"))
    revision = _label(plan["revision"], "revision")
    source = _label(plan["source"], "source")
    day = _label(plan["as_of"], "as_of")
    try:
        if date.fromisoformat(day).isoformat() != day:
            raise ValueError
    except ValueError:
        raise ValueError("as_of 应为有效的 YYYY-MM-DD 日期") from None
    boards = _number(plan["boards"], "boards", 1)
    count = _number(plan["assemblies"], "assemblies", 1)
    if count > boards:
        raise ValueError("每套一片板，实装套数不能超过打板片数")
    assembly = _number(plan["assembly_fen"], "assembly_fen", nullable=True)
    board = _number(plan["board_fen"], "board_fen", nullable=True)
    limits = plan.get("limits")
    if limits is None:
        limits = {}
    _fields(limits, "limits", (), ("unit_fen", "first_fen"))
    unit_cap = _number(limits.get("unit_fen"), "limits.unit_fen", nullable=True)
    first_cap = _number(limits.get("first_fen"), "limits.first_fen", nullable=True)
    base = plan.get("baseline", {})
    if "baseline" in plan:
        _fields(base, "baseline", ("revision", "unit_fen", "first_fen"))
        _label(base["revision"], "baseline.revision")
        for key in ("unit_fen", "first_fen"):
            _number(base[key], f"baseline.{key}")

    refs = _group_parts(plan["bom"], plan["extras"])
    offers = _mapping(plan["offers"], "offers")
    unmatched = refs.keys() ^ offers.keys()
    if unmatched:
        raise ValueError(f"实装料与 offers 不对应 {sorted(unmatched)}")
    pending = []
    lines = [
        _line(code, refs[code], plan["extras"].get(code, 0), count, offers[code], pending)
        for code in sorted(refs)
    ]
    shipping = _mapping(plan["shipping_fen"], "shipping_fen")
    stores = {line["店铺"] for line in lines}
    for store, fee in shipping.items():
        if store not in stores:
            raise ValueError(f"运费表中有未使用的店铺 {store}")
        _number(fee, f"shipping_fen.{store}", nullable=True)
    orders = defaultdict(list)
    for line in lines:
        if line["需购"]:
            orders[line["店铺"]].append(line["货款"])
    shops = {}
    for store, values in orders.items():
        fee = shipping.get(store)
        if fee is None:
            pending.append(f"{store} 运费待核")
        goods = _total(values)
        shops[store] = {"货款": goods, "运费": fee, "含运合计": _total([goods, fee])}

    for name, value in (("单套限额", unit_cap), ("首次支出限额", first_cap),
                        ("装配费", assembly), ("板费", board)):
        if value is None:
            pending.append(f"{name}待核")
    goods = [line["货款"] for line in lines]
    fees = [shop["运费"] for shop in shops.values()]
    unit = _measure([line["单套净用"] for line in lines], unit_cap, base.get("unit_fen"))
    first = _measure(goods + fees + [assembly], first_cap, base.get("first_fen"))
    status = "待核" if pending else "通过"
    if "超限" in (unit["判定"], first["判定"]):
        status = "超限"
    return {
        "费用状态": status, "金额单位": "人民币分", "版本": revision,
        "核价日": day, "费用依据": source, "打板片数": boards, "实装套数": count,
        "基线版本": base.get("revision"), "单套净用": unit, "本批首次支出": first,
        "货款合计": _total(goods), "运费合计": _total(fees), "装配费": assembly,
        "板费": board, "含板合计": _total([first["金额"], board]),
        "待核": pending, "分店": shops, "用料": lines,
    }
