"""只读比较原实装料号的国内参考货款，不参与严格费用判定。"""

from decimal import Decimal, localcontext

from planner import _quotes, evaluate
from supply_import import _check_source, _domestic_store, _draft


def _is_draft(data):
    # 仅允许改变导入草案的假设套数，不能借 revision 覆盖实际 BOM 或库存。
    # Xn 标记某型号在核价表中首次出现的行号。跳过的行只能是已见型号的其他渠道。
    bom = data["bom"]
    if len(set(bom.values())) != len(bom):
        return False
    quotes = [{"mpn": code, "quoted_on": data["as_of"]} for code in bom.values()]
    draft = _draft(quotes)
    capacity = 0
    draft["bom"] = {}
    for index in range(1, 1 + sum(len(p["offers"]) for p in data["parts"].values())):
        ref = f"X{index}"
        if ref in bom and index <= capacity + 1:
            code = draft["bom"][ref] = bom[ref]
            capacity += len(data["parts"][code]["offers"])
    draft["shipping_fen"] = dict.fromkeys(data["shipping_fen"])
    for code, part in draft["parts"].items():
        part["offers"] = data["parts"][code]["offers"]
    return draft == data


def _yuan(value):
    return format(value, "f") if value is not None else None


def _price(offer, line, day):
    if "reference" not in offer:
        return None, "须从国内核价表重新导入"
    if not offer["quoted_on"] <= day <= offer["valid_until"]:
        return None, "核价日不在报价有效期"
    if offer["state"] == "out" or (offer["available"] is not None and offer["available"] < line["需购"]):
        return None, "已知缺货或不足"
    ref = offer["reference"]
    # 用严格计划的取整档位。试算单量后的空档必须截断，不能向前或向后外推。
    exact = dict(ref["tiers"]).get(line["档位起点"])
    if exact is None:
        return None, "取整件数无适用报价"
    return Decimal(exact).scaleb(-2 if ref["unit"] == "fen" else 0), None


def _line(data, original):
    code = original["料号"]
    row = {"料号": code, "每套件数": original["每套件数"]}
    options, issues = [], []
    offers = {(o["store"], o["sku"]): o for o in data["parts"][code]["offers"]}
    for line in _quotes(code, original["位号"], original["每套板外件数"], data):
        if line["供货状态"] == "stock":
            value = data["parts"][code]["stock_fen"]
            if value is None:
                return dict(row, 需购=0, 待核=["库存估值待核"])
            net = Decimal(value).scaleb(-2) * line["每套件数"]
            return dict(row, 需购=0, 供货状态="stock", 单套净用=_yuan(net), 首批参考小计="0")
        if not offers:
            return dict(row, 待核=["无供货渠道"])
        offer = offers[line["店铺"], line["渠道货号"]]
        price, issue = _price(offer, line, data["as_of"])
        buy = line["需购"]
        if issue:
            issues.append(f"{line['店铺']} {buy} 件，{issue}")
            continue
        options.append((price * buy, price, line))
    if not options:
        return dict(row, 待核=issues)
    subtotal, price, line = min(options, key=lambda option: option[:2])
    fields = ("店铺", "渠道货号", "供货状态", "报价日", "有效至", "缺口", "起订", "整包件数", "需购", "档位起点")
    row.update({key: line[key] for key in fields})
    return dict(row, 适用量=line["需购"], 参考单价=_yuan(price),
                单套净用=_yuan(price * line["每套件数"]), 首批参考小计=_yuan(subtotal))


def summarize(data, sets=None):
    if not isinstance(data, dict) or data.get("schema") != "plan-v2":
        raise ValueError("--estimate 只接受导入国内报价的 plan-v2")
    strict = evaluate(data)
    _check_source(data["source"])
    for part in data["parts"].values():
        for offer in part["offers"]:
            _domestic_store(offer["store"])
            _check_source(offer["source"])
    draft = _is_draft(data)
    if sets is not None:
        if not draft:
            raise ValueError("--sets 仅适用于不带 --plan 导入的原始比较草案")
        data = dict(data, assemblies=sets)
    with localcontext() as ctx:
        # 满足 15 位整数、12 位小数的原始单价和任意计划件数、备损及逐行求和。
        ctx.prec = 50 + max(len(str(row["本批需用"] + row["整批备损"])) +
                            len(str(data["parts"][row["料号"]]["stock_fen"])) for row in strict["用料"])
        rows = [_line(data, row) for row in strict["用料"]]
        complete = all("待核" not in row for row in rows)
        totals = {k: _yuan(sum(Decimal(row[k]) for row in rows)) if complete else None
                  for k in ("单套净用", "首批参考小计")}
    result = {
        "命令": "plan --estimate", "估算状态": "已估算" if complete else "待补核",
        "说明": "quote 表示仅报价未受理，非正式放行。不授权采购或打样。按核价日的导入单价估算，"
              "只读阶梯按实购量选档，旧试算取原咨询价，多渠道取本行参考货款较低者。库存、交期及实际到期时点须另核。"
              "首批仅计新购材料，不含运费、装配、工装和板费。",
        "核价日": data["as_of"], "金额单位": "人民币元", "比较草案": draft, "估算套数": data["assemblies"],
        **totals, "用料": rows, "原计划严格费用状态": strict["费用状态"], "放行": False,
    }
    if draft and not complete:
        result["提示"] = "每种每套一件。用 --sets 指定比较套数，按取整后的需购量补核报价。"
    return result, 0 if complete else 1
