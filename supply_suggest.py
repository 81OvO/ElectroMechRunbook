"""从本地高频目录找料。核价限于同一份用户输入中可核对的记录。"""

import argparse
from datetime import date
from decimal import Decimal, localcontext
import json
from pathlib import Path
import re


_CATALOG = Path(__file__).resolve().parent / "data" / "supply.json"
_CODE = re.compile(r"C[0-9]+")
_FIELDS = ("lcsc", "mpn", "package", "category", "group", "reason")
_DOMESTIC = ("cn_url", "cn_query", "cn_status", "cn_library", "cn_reviewed_on")
_OVERSEAS = ("library", "url", "library_market", "reviewed_on")
_LIBRARY = ("basic", "extended", "unknown")


class _Once(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        if getattr(namespace, self.dest, None) is not None:
            raise ValueError("检索参数不能重复")
        setattr(namespace, self.dest, values)


def add_parser(commands):
    parser = commands.add_parser("suggest", allow_abbrev=False, help="离线检索高频常用料和同组候选",
                                 description="仅供比选。同组不保证可直接替换，报价不代表可订或到货。")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--lcsc", action=_Once, help="精确 C 号，保留前导零")
    mode.add_argument("--query", action=_Once, help="关键词用空格分隔，全部命中")
    mode.add_argument("--group", action=_Once, help="精确的目录组名")
    parser.add_argument("--qty", action=_Once, help="该料需采购件数，默认 1")
    parser.add_argument("--limit", action=_Once, help="直接命中的显示上限，默认全部")
    parser.add_argument("--market", choices=("domestic", "international"), action=_Once,
                        help="默认国内立创商城。国际装配库仅供参考，不接受核价表")
    parser.add_argument("--quotes", type=Path, action=_Once, help="国内人民币核价原表，逐行附来源和日期")
    parser.add_argument("--as-of", action=_Once, metavar="YYYY-MM-DD", help="核价比较日，默认本机当天")


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("目录键重复")
    return obj


def _catalog(market="domestic"):
    try:
        items = json.loads(_CATALOG.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique)
    except (OSError, ValueError, RecursionError):
        raise ValueError("请核对同包 data/supply.json 和 UTF-8 JSON 格式") from None
    if not isinstance(items, list) or not items:
        raise ValueError("高频目录应为非空数组")
    seen, groups = set(), {}
    rows = []
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("keywords"), list):
            raise ValueError("高频目录行或关键词格式错误")
        keys = (*_FIELDS, *_DOMESTIC, *_OVERSEAS, "cn_package_status")
        fields = [item.get(name) for name in keys] + item["keywords"]
        if item.get("cn_package_status") == "pending":
            if item.get("cn_package") is not None:
                raise ValueError("待核国内封装不应填值")
        elif item.get("cn_package_status") in ("matched", "coarse", "different"):
            fields.append(item.get("cn_package"))
        else:
            raise ValueError("国内封装核对状态错误")
        if not all(isinstance(v, str) and v.strip() == v and v.isprintable() and v for v in fields):
            raise ValueError("高频目录缺少有效文本字段")
        code, group = item["lcsc"], item["group"]
        if not _CODE.fullmatch(code) or code in seen:
            raise ValueError("目录 C 号格式错误或重复")
        seen.add(code)
        if item["library"] not in _LIBRARY or not item["url"].startswith("https://"):
            raise ValueError("目录库别或来源链接无效")
        if item["cn_query"] != code or item["cn_library"] != "unknown":
            raise ValueError("国内核验编号或库别错误")
        status, url = item["cn_status"], item["cn_url"]
        if not ((status == "manual_check" and url == "https://www.szlcsc.com/") or
                (status == "identity_checked" and re.fullmatch(r"https://item\.szlcsc\.com/[0-9]+\.html", url))):
            raise ValueError("国内核验状态或官方入口错误")
        signature = (group, item["package"].casefold())
        if groups.setdefault(group.casefold(), signature) != signature:
            raise ValueError("目录组名有歧义或同组封装不一致")
        local = (*_DOMESTIC, "cn_package_status", "cn_package") if market == "domestic" else _OVERSEAS
        rows.append({key: item.get(key) for key in ("lcsc", *local, *_FIELDS[1:], "keywords")})
    return rows


def _positive(value, name):
    if not re.fullmatch(r"[0-9]+", value) or len(value) > 18 or int(value) < 1:
        raise ValueError(f"{name} 应为最多 18 位的正整数")
    return int(value)


def _filter(args):
    if args.lcsc is not None:
        code = args.lcsc.upper()
        if not _CODE.fullmatch(code):
            raise ValueError("--lcsc 应为 C 加数字，保留前导零")
        return lambda row: row["lcsc"] == code
    if args.group is not None:
        group = args.group.strip().casefold()
        if not group:
            raise ValueError("--group 不能为空")
        return lambda row: row["group"].casefold() == group
    if args.query is None:
        return lambda row: True
    terms = args.query.casefold().split()
    if not terms:
        raise ValueError("--query 不能为空")

    # 1uF 不能命中 0.1uF，5V 不能命中 25V。其余文字仍允许部分匹配。
    codes, patterns = set(), []
    for term in terms:
        if _CODE.fullmatch(term.upper()):
            codes.add(term.upper())
            continue
        left = r"(?<![0-9.])" if term[0].isdigit() else ""
        right = r"(?![0-9.])" if term[-1].isdigit() else ""
        patterns.append(re.compile(left + re.escape(term) + right))

    def matches(row):
        if codes and codes != {row["lcsc"]}:
            return False
        fields = [row["mpn"], row["package"], row.get("cn_package") or "",
                  row["category"], row["group"], *row["keywords"]]
        text = [field.casefold() for field in fields]
        return all(any(pattern.search(field) for field in text) for pattern in patterns)

    return matches


def _read(args):
    if args.quotes is None:
        if args.as_of is not None:
            raise ValueError("--as-of 仅配合 --quotes 使用")
        return None, {}
    day = date.today().isoformat() if args.as_of is None else args.as_of
    try:
        if date.fromisoformat(day).isoformat() != day:
            raise ValueError
    except ValueError:
        raise ValueError("--as-of 应为有效的 YYYY-MM-DD") from None
    from supply_import import read_quotes

    try:
        quotes = read_quotes(args.quotes)
    except (OSError, ValueError, RecursionError):
        raise ValueError("国内核价原表无效，请按 supply import 检查市场、来源、日期及格式") from None
    if any(q["market"] != "domestic" or q["currency"] != "CNY" for q in quotes):
        raise ValueError("仅接收国内人民币核价表")
    return day, {q["lcsc"]: q for q in quotes}


def _price(quote, buy, covered):
    """用原表价档试算，整数分另按 plan-v2 的可表示范围输出。"""
    start, value = next(((n, p) for n, p in reversed(quote["original_tiers"]) if n <= buy),
                        (None, None))
    result = dict(tier_min=start, unit_yuan=None, amount_yuan=None, unit_fen=None, amount_fen=None,
                  plan_note="plan-v2 仅接受整数分单价，本档单价待核")
    if value is None:
        return result
    with localcontext() as ctx:
        # 精度覆盖完整单价有效数字、整包数量及元分换算，绝不借用默认 28 位截断乘积。
        unit = Decimal(value)
        ctx.prec = len(unit.as_tuple().digits) + len(str(buy)) + 2
        if quote["original_unit"] == "fen":
            unit = unit.scaleb(-2)
        elif quote["original_unit"] != "CNY":
            raise ValueError("国内核价单位错误")
        result["unit_yuan"] = format(unit, "f")
        if covered:
            result["amount_yuan"] = format(unit * buy, "f")
        fen = unit.scaleb(2)
        if fen == fen.to_integral_value():
            result.update(unit_fen=int(fen), amount_fen=int(fen) * buy if covered else None,
                          plan_note="单价可按整数分表示，仍须另用 plan 核算")
        else:
            result["plan_note"] = "plan-v2 仅接受整数分单价，本档含分以下尾数，保留元原值，不取整"
    return result


def _rank(row, quote, day, qty):
    """不以库别推断起购量。库存与价格只按同一报价的整包采购数比较。"""
    row["quote"] = None
    if quote is None:
        return 1, 0, "未匹配核价记录"
    if quote["mpn"] not in (row["lcsc"], row["mpn"]):
        return 1, 0, "原厂型号不一致，未采用报价"
    if not quote["quoted_on"] <= day <= quote["valid_until"]:
        return 1, 0, "报价不在比较日有效期内"
    pack = quote["pack"]
    buy = (max(qty, quote["moq"]) + pack - 1) // pack * pack
    summary = {k: quote[k] for k in ("market", "currency", "store", "source_status", "quoted_on", "valid_until", "state",
                                      "moq", "pack", "available", "lead_days")}
    available = quote["available"]
    shortage = quote["state"] == "out" or (available is not None and available < buy)
    summary.update(buy=buy, **_price(quote, buy, not shortage and available is not None))
    if shortage:
        summary["amount_reason"] = "缺货或库存不足整包采购量"
    elif available is None:
        summary["amount_reason"] = "库存待核"
    elif summary["unit_yuan"] is None:
        summary["amount_reason"] = "适用档单价待核"
    else:
        summary["amount_reason"] = "按整包报价试算，未含运费，不证明可订或到货"
    row["quote"] = summary
    extra = buy - qty
    if shortage:
        return 3, extra, summary["amount_reason"]
    if extra:
        return 2, extra, "起购量或整包导致超购"
    if summary["unit_yuan"] is None or available is None:
        return 1, 0, summary["amount_reason"]
    return 0, 0, "报价有适用价档且所列库存覆盖需求"


def _live_args(row, qty):
    # 只生成本人选定一颗后可使用的参数。不要把快照的整包数当作新的缺口。
    if len(row["lcsc"]) > 33 or qty > 2_147_483_647:
        row.update(live_argv=None, live_note="编号或缺口超出 live 范围，请手工核对")
    else:
        row["live_argv"] = ["emr.py", "supply", "live", "--lcsc", row["lcsc"],
                            "--qty", str(qty), "--authorize"]


def run(args):
    market = args.market or "domestic"
    if market == "international" and (args.quotes is not None or args.as_of is not None):
        raise ValueError("国际装配库仅供参考，不能混用国内核价")
    qty = 1 if args.qty is None else _positive(args.qty, "--qty")
    limit = None if args.limit is None else _positive(args.limit, "--limit")
    matches = _filter(args)
    day, quotes = _read(args)
    rows = _catalog(market)

    def priority(row):
        if market == "international":
            row.update(quote=None, rank_reason="仅供国际装配库检索，未核价")
            return _LIBRARY.index(row["library"]), row["lcsc"]
        tier, extra, reason = _rank(row, quotes.get(row["lcsc"]), day, qty)
        row["rank_reason"] = reason
        return tier, extra, row["cn_status"] != "identity_checked", row["lcsc"]

    rows.sort(key=priority)
    hits = [row for row in rows if matches(row)]
    shown = hits[:limit]
    groups = {row["group"]: [] for row in shown}
    for row in rows:
        if row["group"] in groups:
            if market == "domestic":
                _live_args(row, qty)
            groups[row["group"]].append(row)
    scope = ("国内立创商城优先。请按 cn_url 核对 cn_query。identity_checked 仅核商品身份，"
             "manual_check 须手工查编号。国内库别待核，国内封装见 cn_package，coarse 只给出粗分类。"
             "本次仅离线推荐。无需制表，选定一颗且本人同意授权后方可用 Python 执行该行 live_argv，勿批量执行。"
             "只接收经确认的国内人民币表，未标市场按国内处理。"
             "报价由输入声明，不证明可订或到货。单行试算未含运费，请另用 plan 核算。"
             if market == "domestic" else "仅供国际装配库参考，不能推断国内库别或供货。")
    if not hits:
        if args.lcsc is not None:
            retry = "请核对精确 C 编号及前导零，或改用 --query 查型号。"
        elif args.group is not None:
            retry = "请用 --query 查关键词，再从结果复制完整 group 名。"
        else:
            retry = "多个关键词须全部命中，请减少关键词或换用通用名，例如 --query LED。"
        scope = "本地目录无匹配，不能据此判断市场缺货。" + retry + scope
    return {
        "market": market,
        "scope": scope + "限本地高频目录。关键词仅作检索，同组非直接替换，须复核脚位、额定值、保护与工艺。",
        "total": len(hits), "matches": shown, "groups": groups, "qty": qty, "as_of": day,
    }
