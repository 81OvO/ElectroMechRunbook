"""将本地核价表转为 plan-v2。全程离线，报价不等于可订或到货。"""

import argparse
import csv
from datetime import date
from decimal import Decimal
from hashlib import sha256
import io
import json
from pathlib import Path
import re
import unicodedata


_COLUMNS = {
    "lcsc": ("立创编号", "立创料号", "立创商城编号", "商品编号", "商品编码", "嘉立创编号",
             "LCSC Part #", "LCSC Part Number", "LCSC编号", "LCSC Part", "C编码", "商品C编码"),
    "mpn": ("原厂型号", "厂家型号", "制造商型号", "型号", "Manufacturer Part Number", "推荐匹配型号"),
    "available": ("库存", "商城库存", "库存数量", "可用库存", "库存数", "可售库存", "stock"),
    "moq": ("起购量", "起订量", "最小起订量", "最小起购量", "最小购买量"),
    "pack": ("最小包装倍数", "最小包装", "最小包装数量", "包装倍数", "购买倍数", "整包件数", "multiple"),
    "tiers": ("阶梯单价(分)", "阶梯价(分)", "tiers_fen"),
    "tiers_yuan": ("阶梯单价(元)", "阶梯价(元)", "阶梯价", "阶梯单价"),
    "unit_price": ("单价(元)", "含税单价(元)", "单价", "unit_yuan"),
    "unit_fen": ("单价(分)",),
    "currency": ("币种", "货币"),
    "market": ("市场", "站点"),
    "source_status": ("来源状态",),
    "quoted_on": ("报价日期", "核价日期", "快照日期"),
    "valid_until": ("有效至", "报价有效期"),
    "lead_days": ("交期天数", "交期(天)"),
    "state": ("供货状态",),
    "store": ("店铺", "渠道"),
    "package": ("包装", "包装方式"),
}
# 云表的原始需求与匹配状态只供核对。购买数量不是库存、起订量或包装倍数。
_CONTEXT = {"品牌", "品牌名称", "商品名称", "封装", "封装规格", "描述", "位号", "序号", "备注", "参数",
         "原品牌", "原封装", "原参数", "单套用量", "备损量", "购买数量", "物料编码", "交付方式",
         "原型号", "原C编码", "匹配结果"}
_NAMES = {name.casefold(): key for key, names in _COLUMNS.items() for name in (key, *names)}
_STATUSES = ("snapshot", "live", "verified_order")
_DOMESTIC = {"立创商城": "立创商城", "szlcsc": "立创商城", "szlcsc.com": "立创商城",
             "www.szlcsc.com": "立创商城", "嘉立创": "嘉立创", "嘉立创国内": "嘉立创"}


def _domestic_store(value):
    # 不按币种、编号或包含 LCSC 字样推断市场。旧版裸 LCSC 也可能指海外。
    store = _DOMESTIC.get(_label(value, "store").casefold())
    if store is None:
        raise ValueError("仅收国内立创商城或嘉立创，拒绝国际站及不明店名。"
                         "旧 LCSC 须先核实市场，并在副本同步核对店名和运费键")
    return store


def _check_source(value):
    # 国内店名也可能挂着旧的国际站报价。只排除明确冲突，不以文本匹配充当来源证明。
    text = unicodedata.normalize("NFKC", value).casefold().replace("。", ".")
    compact = re.sub(r"\s+", "", text)
    if re.search(r"(?<!sz)lcsc\.com|jlcpcb\.com|国际|海外|境外|international|overseas|"
                 r"美元|欧元|港币|日元", compact) or re.search(
                     r"(?<![a-z])(?:usd|eur|hkd|jpy|gbp)(?![a-z])", text):
        raise ValueError("来源含国际市场或外币标识，请先分开核验国内报价")


class _Once(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        if getattr(namespace, self.dest, None) is not None:
            raise ValueError("选项重复")
        setattr(namespace, self.dest, values)


def add_parser(commands):
    parser = commands.add_parser("import", help="国内核价表转为新 plan-v2 文件", allow_abbrev=False,
                                 description="仅导入国内人民币报价，缺省按国内立创商城处理。"
                                             "未提供计划时生成每料一件的待核比较草案。")
    parser.add_argument("input", type=Path, help="CSV、TSV 或 JSON 数组，人民币单价")
    parser.add_argument("--plan", type=Path, action=_Once, help="待更新的 plan-v2 原件，只读")
    parser.add_argument("--output", type=Path, action=_Once, required=True, help="新建 .json，不覆盖")
    parser.add_argument("--source-status", choices=_STATUSES, action=_Once, help="整表声明，须与行内值一致")
    parser.add_argument("--quoted-on", action=_Once, help="整表快照日期 YYYY-MM-DD，须与行内值一致")


def _pairs(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("JSON 键重复")
        obj[key] = value
    return obj


def _reject(value):
    raise ValueError("不支持该 JSON 数值")


def _json(text, *, plan=False):
    try:
        return json.loads(text, object_pairs_hook=_pairs, parse_constant=_reject,
                          parse_float=_reject if plan else Decimal)
    except (ValueError, RecursionError, ArithmeticError):
        raise ValueError("JSON 格式、数字或重复键错误") from None


def _columns(keys):
    result = []
    for original in keys:
        name = original.strip().replace("（", "(").replace("）", ")")
        key = name if name in _CONTEXT else _NAMES.get(name.casefold())
        if not key:
            raise ValueError("核价表含未知列，请核对字段、币种及单价单位")
        if key in result:
            raise ValueError("核价表含重复或同义列")
        result.append(key)
    return result


def _rows(raw, ext):
    if ext == ".json":
        rows = _json(raw.decode("utf-8-sig"))
        if not isinstance(rows, list):
            raise ValueError("核价 JSON 顶层须为数组")
        for obj in rows:
            if not isinstance(obj, dict):
                raise ValueError("核价行须为对象")
            yield dict(zip(_columns(obj), obj.values(), strict=True))
        return
    if ext not in (".csv", ".tsv"):
        raise ValueError("仅支持 .csv、.tsv 或 .json")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("gb18030")
    reader = csv.reader(io.StringIO(text, newline=""), strict=True, delimiter="," if ext == ".csv" else "\t")
    columns = _columns(next(reader, []))
    for row in reader:
        if not row:
            continue
        if len(row) != len(columns):
            raise ValueError("核价数据列数与表头不一致")
        yield dict(zip(columns, row))


def _blank(value):
    return value is None or value == ""


def _label(value, name):
    if not isinstance(value, str) or not value or value != value.strip() or not value.isprintable():
        raise ValueError(f"{name} 须为无首尾空白的非空文本")
    return value


def _number(value, name, *, nullable=False):
    if nullable and _blank(value):
        return None
    if isinstance(value, str) and re.fullmatch("[0-9]{1,18}", value):
        value = int(value)
    if type(value) is not int or not (0 if nullable else 1) <= value < 10**18:
        raise ValueError(f"{name} 应为{'非负' if nullable else '正'}整数件数或天数")
    return value


def _day(value):
    try:
        if date.fromisoformat(_label(value, "日期")).isoformat() == value:
            return value
    except ValueError:
        pass
    raise ValueError("日期应为 YYYY-MM-DD")


def _provenance(row, name, fallback):
    value = row.get(name)
    if _blank(value):
        value = fallback
    if fallback is not None and fallback != value:
        raise ValueError(f"{name} 与整表声明冲突")
    return _label(value, name)


def _price(value, yuan):
    if _blank(value):
        return None, None
    # JSON 小数经 Decimal 精确读取。避免极小值转成科学计数法，也不展开巨大指数。
    if isinstance(value, Decimal) and -12 <= value.as_tuple().exponent <= 14:
        text = format(value, "f")
    else:
        text = str(value)
    if not re.fullmatch(r"[0-9]{1,15}(?:\.[0-9]{1,12})?", text):
        raise ValueError("金额须为正十进制单价或留空")
    fen = Decimal(text) * (100 if yuan else 1)
    if fen <= 0:
        raise ValueError("零价或负价不作有效报价，缺价请留空")
    # plan-v2 限整数分。小于一分的尾数不能向任一方向静默取整。
    return (int(fen) if fen == int(fen) else None), text


def _prices(row, moq, pack):
    keys = [k for k in ("tiers", "tiers_yuan", "unit_price", "unit_fen") if not _blank(row.get(k))]
    if len(keys) > 1:
        raise ValueError("单价、阶梯和金额单位不能混填")
    key = keys[0] if keys else "unit_fen"
    yuan = key in ("unit_price", "tiers_yuan")
    pairs = row.get(key)
    if not key.startswith("tiers"):
        pairs = [[1, pairs]]
    elif isinstance(pairs, str):
        pairs = _json(pairs)
    if not isinstance(pairs, list):
        raise ValueError("阶梯应为 JSON 数组")
    tiers, original = [], []
    for pair in pairs:
        if not isinstance(pair, list) or len(pair) != 2:
            raise ValueError("每档应为 [起点件数, 单价]")
        start = _number(pair[0], "档位起点")
        if tiers and start <= tiers[-1][0]:
            raise ValueError("阶梯起点应严格递增")
        price, exact = _price(pair[1], yuan)
        tiers.append([start, price])
        original.append([start, exact])
    if not tiers or tiers[0][0] > ((moq + pack - 1) // pack) * pack:
        tiers.insert(0, [1, None])
    return tiers, original, "CNY" if yuan else "fen"


def _quote(row, status, day):
    lcsc = _label(row.get("lcsc"), "lcsc")
    if not re.fullmatch(r"C[0-9]+", lcsc):
        raise ValueError("lcsc 应为大写 C 加数字")
    if "匹配结果" in row and row["匹配结果"] != "完全匹配":
        raise ValueError("请先核实云表匹配结果，待确认或无法匹配不可导入")
    for original, key in (("原C编码", "lcsc"), ("原型号", "mpn")):
        if not _blank(row.get(original)) and row[original] != row.get(key):
            raise ValueError("原始需求与匹配结果不同或未提供对应字段，请先核对")
    if row.get("currency", "CNY") not in ("CNY", "RMB", "人民币"):
        raise ValueError("仅支持人民币核价，请先核对币种")
    if _label(row.get("market", "domestic"), "market").casefold() not in ("domestic", "cn", "国内"):
        raise ValueError("仅导入国内市场，国际站报价不可混入")
    store = _domestic_store(row.get("store", "立创商城"))
    if not _blank(row.get("备注")):
        _check_source(_label(row["备注"], "备注"))
    source = _provenance(row, "source_status", status)
    if source not in _STATUSES:
        raise ValueError("来源状态应为 snapshot、live 或 verified_order")
    quoted = _day(_provenance(row, "quoted_on", day))
    until = quoted if _blank(row.get("valid_until")) else _day(row["valid_until"])
    if until < quoted:
        raise ValueError("有效期早于报价日")
    available = _number(row.get("available"), "available", nullable=True)
    lead = _number(row.get("lead_days"), "lead_days", nullable=True)
    moq = _number(row.get("moq"), "moq")
    pack = _number(row.get("pack"), "pack")
    tiers, original, unit = _prices(row, moq, pack)
    state = "quote" if _blank(row.get("state")) else row["state"]
    if state in ("orderable", "accepted"):
        if source != "verified_order":
            raise ValueError("仅明确核实的订单来源可声明可订或已受理")
    elif state not in ("quote", "out"):
        raise ValueError("不支持该供货状态")
    if available == 0:
        state = "out"
    elif available is None or lead is None or all(price is None for _, price in tiers):
        if state != "out":
            state = "quote"
    return {
        "lcsc": lcsc, "mpn": _label(row.get("mpn", lcsc), "mpn"),
        "available": available, "moq": moq, "pack": pack, "tiers": tiers,
        "original_tiers": original, "original_unit": unit,
        "source_status": source, "quoted_on": quoted, "valid_until": until,
        "lead_days": lead, "state": state,
        "store": store, "market": "domestic", "currency": "CNY",
        "package": _label(row.get("package", "待核"), "package"),
    }


def _read(path, status=None, day=None):
    try:
        raw = path.read_bytes()
        quotes = []
        seen = set()
        for index, row in enumerate(_rows(raw, path.suffix.lower()), 1):
            try:
                quote = _quote(row, status, day)
            except ValueError as exc:
                raise ValueError(f"核价第 {index} 条数据，{exc}") from None
            if quote["lcsc"] in seen:
                raise ValueError("立创编号重复，请将同料阶梯合并到一行")
            seen.add(quote["lcsc"])
            quotes.append(quote)
    except (OSError, UnicodeError, csv.Error):
        raise ValueError("无法读取核价文件，请核对路径、编码和分隔符") from None
    if not quotes:
        raise ValueError("核价表无数据")
    return quotes, sha256(raw).hexdigest()


def read_quotes(path):
    """供离线推荐复用，要求原表按行提供来源状态和日期。"""
    return _read(Path(path))[0]


def _draft(quotes):
    # 商品行没有电路、数量、保护或实装证据，保留故障核验和各项费用阻塞。
    plan = {
        "schema": "plan-v2", "revision": "SUPPLY-DRAFT",
        "as_of": max(q["quoted_on"] for q in quotes),
        "source": "每个型号假设一件的比较草案，非实装清单。须另核功能、库存、工艺、交期和费用。",
        "boards": 1, "assemblies": 1, "process": "待核", "max_lead_days": 0,
        "bom": {}, "extras": {}, "pullups": {}, "parts": {}, "requirements": {},
        "shipping_fen": {}, "assembly_fen": None, "tooling_fen": None, "board_fen": None,
    }
    for index, q in enumerate(quotes, 1):
        code = q["mpn"]
        if code in plan["parts"]:
            continue
        plan["bom"][f"X{index}"] = code
        common = dict(function="待核", pins="待核", footprint="待核", protection=[])
        plan["requirements"][code] = dict(common, locked=True, alternatives=[], bounds={})
        plan["parts"][code] = dict(common, fault_ok=None, process="待核", ratings={},
                                   spare=0, stock=[], stock_fen=None, offers=[])
    return plan


def _verify(plan):
    from planner import ShippingChannelError, evaluate
    try:
        return evaluate(plan)
    except ShippingChannelError:
        raise
    except (ValueError, KeyError, IndexError, TypeError, ArithmeticError, RecursionError):
        raise ValueError("计划未通过 plan-v2 输入检查，请单独运行 plan 核对格式、渠道及组合数") from None


def _fingerprint(code, offer, unit, tiers):
    # 检出误改、串料或档位漂移。原表摘要由导入者留存复核，这里不证明来源真实。
    fields = {k: v for k, v in offer.items() if k != "reference"}
    raw = json.dumps([code, fields, unit, tiers], sort_keys=True, separators=(",", ":"))
    return sha256(raw.encode("ascii")).hexdigest()


def validate_reference(code, offer):
    ref = offer["reference"]
    error = "国内报价参考字段不一致，请从核价原表重新导入"
    if not isinstance(ref, dict) or set(ref) != {"unit", "tiers", "sha256"}:
        raise ValueError(error)
    unit, tiers = ref["unit"], ref["tiers"]
    if (unit not in ("CNY", "fen") or not isinstance(tiers, list)
            or ref["sha256"] != _fingerprint(code, offer, unit, tiers)
            or not re.fullmatch(r"C[0-9]+", offer["sku"])
            or _domestic_store(offer["store"]) != offer["store"]):
        raise ValueError(error)
    source = re.fullmatch(r"(live|snapshot|verified_order) ([0-9-]+) 国内 CNY 用户声明 SHA256 [a-f0-9]{64}",
                          offer["source"])
    if (not source or source[2] != offer["quoted_on"]
            or (offer["state"] not in ("quote", "out") and source[1] != "verified_order")):
        raise ValueError(error)
    key = "tiers_yuan" if unit == "CNY" else "tiers"
    if _prices({key: tiers}, offer["moq"], offer["pack"]) != (offer["tiers"], tiers, unit):
        raise ValueError(error)


def _merge(plan, quotes, digest):
    # 先核对整份计划，防止未匹配旧行或备选渠道借用国际站供货及运费。
    _check_source(plan["source"])
    shipping = {}
    for name, fee in plan["shipping_fen"].items():
        store = _domestic_store(name)
        if store in shipping:
            raise ValueError("国内渠道别名的运费键重复，请先核实")
        shipping[store] = fee
    plan["shipping_fen"] = shipping
    for part in plan["parts"].values():
        for offer in part["offers"]:
            offer["store"] = _domestic_store(offer["store"])
            _check_source(offer["source"])
    warnings = []
    for q in quotes:
        code, sku, store = q["mpn"], q["lcsc"], q["store"]
        if code not in plan["parts"]:
            raise ValueError("核价型号与计划 parts 键不完全匹配")
        offers = plan["parts"][code]["offers"]
        old = next((o for o in offers if o["store"] == store and o["sku"] == sku), None)
        if old:
            if old["quoted_on"] > q["quoted_on"]:
                raise ValueError("拒绝用更早的记录覆盖同渠道报价")
            offers.remove(old)
        for offer in offers:
            if offer["store"] == store:
                raise ValueError("同店同型号存在不同货号，请先核实包装和渠道，拆分后再导入")
        keys = ("available", "moq", "pack", "tiers", "lead_days", "state", "quoted_on",
                "valid_until", "store", "package")
        offer = {key: q[key] for key in keys}
        offer.update(sku=sku, source=f"{q['source_status']} {q['quoted_on']} 国内 CNY 用户声明 SHA256 {digest}")
        unit, tiers = q["original_unit"], q["original_tiers"]
        offer["reference"] = dict(unit=unit, tiers=tiers, sha256=_fingerprint(code, offer, unit, tiers))
        offers.append(offer)
        plan["shipping_fen"].setdefault(store, None)
        if q["available"] is None:
            warnings.append(f"{sku} 库存待核")
        if q["lead_days"] is None:
            warnings.append(f"{sku} 交期待核")
        if q["state"] == "quote":
            warnings.append(f"{sku} 仅报价")
        if q["state"] == "out":
            warnings.append(f"{sku} 缺货")
        if not q["quoted_on"] <= plan["as_of"] <= q["valid_until"]:
            warnings.append(f"{sku} 计划核价日不在有效期")
        for start, price in q["tiers"]:
            if price is None:
                warnings.append(f"{sku} {start} 件起缺价或无法精确表示为整数分，原值见 original_tiers")
    return warnings


def run(args):
    quotes, digest = _read(args.input, args.source_status, args.quoted_on)
    if args.plan is None:
        plan = _draft(quotes)
    else:
        try:
            plan = _json(args.plan.read_text(encoding="utf-8-sig"), plan=True)
        except (OSError, UnicodeError):
            raise ValueError("无法读取 UTF-8 计划") from None
        _verify(plan)
    warnings = _merge(plan, quotes, digest)
    report = _verify(plan)
    if args.output.suffix.lower() != ".json":
        raise ValueError("输出须为新的 .json 文件")
    try:
        data = (json.dumps(plan, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
        with args.output.open("xb") as stream:
            stream.write(data)
    except (OSError, UnicodeError):
        raise ValueError("无法新建计划，请核对路径、字符、可写空间及同名文件") from None
    return {
        "quotes": quotes, "warnings": warnings, "input_sha256": digest,
        "plan_sha256": sha256(data).hexdigest(), "draft": args.plan is None,
        "as_of": plan["as_of"], "费用状态": report["费用状态"], "阻塞": report["阻塞"],
        "market": "domestic", "currency": "CNY",
        "说明": "仅按用户声明导入，缺省国内立创商城、人民币，未联网核实。保留计划核价日、其他国内渠道及已填运费，请另核。"
              "草案按每型号一件。严格核价不计缺价或非整数分。plan --estimate 可按原始精度参考估算。不确认订单、到货或放行。",
    }

