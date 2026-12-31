"""国内优先。仅显式选择国际站时使用 LCSC.COM Item Details API。"""

from datetime import datetime, timezone
from decimal import Decimal, localcontext
from hashlib import sha1
from http.client import HTTPSConnection
import json
from os import getenv
import re
import secrets
import ssl
import time
from urllib.parse import urlencode


_LIMIT = 1024 * 1024
_MAX = 2_147_483_647
_CURRENCY = "CNY"
_BAD = "LCSC 响应无效，请核对接口版本或改用 supply import 导入快照"


def add_parser(commands):
    parser = commands.add_parser("live", allow_abbrev=False, help="供货核对，默认国内立创商城",
                                 description="国内默认离线。仅显式选择国际站才读取 LCSC_API_KEY 和 LCSC_API_SECRET。")
    parser.add_argument("--authorize", action="count", default=0,
                        help="仅国内，在 Windows 本机打开浏览器由本人授权本次查询，约 10 分钟内完成，可 Ctrl+C 取消")
    parser.add_argument("--market", action="append", choices=("domestic", "international"),
                        help="默认 domestic，international 仅供独立查询海外 LCSC，不作国内核价")
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--model", action="append", help="国内授权查询，可重复 1–10 个精确原厂型号")
    target.add_argument("--lcsc", action="append", help="国内可重复 1–10 个精确 C 号，保留前导零")
    parser.add_argument("--qty", action="append", help="每料所需件数，默认为 1")
    parser.add_argument("--delivery", action="count", default=0, help="国内授权后另核同号发货信息")
    parser.add_argument("--quote", action="count", default=0, help="国内授权后试算，新版仅本地计算，旧版另发指定量试算，未下单")
    parser.add_argument("--export", action="append", help="仅试算，可写入新的国内 .json 或 .csv 快照")


def _target(number):
    key, secret = getenv("LCSC_API_KEY"), getenv("LCSC_API_SECRET")
    if not key or not secret or not key.strip() or not secret.strip():
        raise ValueError("缺少 LCSC_API_KEY 或 LCSC_API_SECRET，未联网。请用 supply import 导入本地核价快照")
    if any(len(v) > 512 or not v.isascii() or not v.isprintable() or v != v.strip()
           for v in (key, secret)):
        raise ValueError("LCSC 环境变量格式异常，未联网。请核对配置或用 supply import 导入快照")
    nonce = secrets.token_hex(8)
    stamp = str(int(time.time()))
    # 同版 /docs/index.html 的签名规则。secret 仅参与本地签名。
    payload = f"key={key}&nonce={nonce}&secret={secret}&timestamp={stamp}"
    try:
        signature = sha1(payload.encode("utf-8")).hexdigest()
    except ValueError:
        raise ValueError("当前环境不支持 LCSC 此版签名，请用 supply import") from None
    query = urlencode(dict(key=key, nonce=nonce, timestamp=stamp, signature=signature,
                           product_number=number, currency=_CURRENCY))
    return f"/rest/wmsc2agent/product/info/{number}?{query}"


def _check(code):
    if type(code) is not int:
        raise ValueError(_BAD)
    if code in (401, 403, 5002, 5003):
        raise ValueError("LCSC 拒绝访问，请核对凭据、授权和 IP 白名单")
    if code in (429, 430):
        raise ValueError("LCSC 限流，请按官方配额稍后再查或用 supply import")
    if code != 200:
        raise ValueError("LCSC 请求失败，请核对接口权限、参数和系统时间或用 supply import")


def _fetch(target):
    # 直接使用固定域名和系统信任链，不走环境代理或重定向，不启用 TLS 密钥日志。
    try:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.load_default_certs()
        connection = HTTPSConnection("ips.lcsc.com", timeout=10, context=context)
        try:
            connection.set_debuglevel(0)
            connection.request("GET", target, headers={"Accept": "application/json"})
            with connection.getresponse() as response:
                status = response.status
                raw = response.read(_LIMIT + 1) if status == 200 else b""
                # 有上限的 read 遇到提前断流可能返回短内容，即使前缀恰好是完整 JSON。
                remaining = response.length if status == 200 else None
        finally:
            connection.close()
    except TimeoutError:
        raise ValueError("LCSC 查询超时，请稍后再查或用 supply import") from None
    except Exception:
        # 传输层异常可能包含带认证参数的地址、定位头或服务端原文。
        raise ValueError("LCSC 连接或读取失败，请检查网络与证书或用 supply import") from None
    _check(status)
    if len(raw) > _LIMIT or remaining not in (None, 0):
        raise ValueError(_BAD)
    return raw


def _unique(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError(_BAD)
    return data


def _invalid(_):
    raise ValueError(_BAD)


def _product(raw, number):
    try:
        obj = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique,
                         parse_float=Decimal, parse_constant=_invalid)
    except (ValueError, ArithmeticError, RecursionError):
        raise ValueError(_BAD) from None
    if not isinstance(obj, dict):
        raise ValueError(_BAD)
    _check(obj.get("code"))
    product = obj.get("result")
    if obj.get("success") is not True or not isinstance(product, dict):
        raise ValueError(_BAD)
    if product.get("number") != number:
        raise ValueError("LCSC 未返回精确匹配的编号，拒用报价")
    return product


def _count(value, lower=1):
    if type(value) is not int or not lower <= value <= _MAX:
        raise ValueError(_BAD)
    return value


def _price(value):
    if value is None:
        return None
    if type(value) not in (int, Decimal):
        raise ValueError(_BAD)
    amount = Decimal(value)
    if not amount.is_finite() or amount <= 0 or amount.adjusted() > 11 or amount.as_tuple().exponent < -12:
        raise ValueError(_BAD)
    return format(amount, "f")


def _prices(rows, buy):
    if rows is None:
        rows = []
    if not isinstance(rows, list):
        raise ValueError(_BAD)
    tiers = []
    for row in rows:
        if not isinstance(row, dict) or row.get("currency") != _CURRENCY:
            raise ValueError(_BAD)
        minimum = _count(row.get("min_qty"))
        maximum = row.get("max_qty")
        if maximum is not None:
            _count(maximum, minimum)
        tiers.append(dict(min_qty=minimum, max_qty=maximum, price=_price(row.get("price"))))
    tiers.sort(key=lambda t: t["min_qty"])
    unit, previous = None, 0
    for tier in tiers:
        if tier["min_qty"] <= previous:
            raise ValueError("LCSC 价格区间重叠，拒用报价")
        # 无明确上界时，只能确认起点的单价。
        previous = tier["max_qty"] if tier["max_qty"] is not None else tier["min_qty"]
        if tier["min_qty"] <= buy <= previous:
            unit = tier["price"]
    return tiers, unit


def _quote_summary(report):
    """仅重排已校验的国内试算字段，保留原始十进制字符串和未知项。"""
    if report.get("quote_source") == "readonly_tiers":
        lines = [dict(lcsc=row["lcsc"], SMT库别=row["smtLabel"], 近期销量=row["recentlySalesCount"],
                      热门=row["isHot"], 发货时效=row["deliveryDate"], 需求量=row["requested"],
                      起订量=row["moq"], 购买倍数=row["pack"], 适用量=row["buy_qty"],
                      现货=row["available"], 短缺=row["shortfall"],
                      参考单价=row["unit_price"], 参考小计=row["subtotal"])
                 for row in report.get("items", [report])]
        return dict(币种="CNY", 放行=False, 说明="只读阶梯参考。仅报价未受理，非正式放行。"
                    "缺货行仅作算术比较，不含运费与板费。", 明细=lines)
    lines = [
        dict(lcsc=row["lcsc"], SMT库别=row["smtLabel"], 近期销量=row["recentlySalesCount"],
             热门=row["isHot"], 发货时效=row["deliveryDate"], 需求量=row["requested"],
             起订量=row["moq"], 购买倍数=row["pack"], 适用量=row["productOrderNumber"],
             原价单价=row["productConsultPrice"], 原价小计=row["consult_subtotal"],
             折扣单价=row["productDiscountPrice"], 折扣小计=row["discount_subtotal"])
        for row in report.get("items", [report])
    ]
    return dict(币种="CNY", 放行=False, 说明="仅报价未受理，非正式放行。仅适用所列数量，不含运费与板费。", 明细=lines)


def run(args):
    from supply_mcp import validate_codes, export_target, export_rows
    targets = args.model or args.lcsc
    if args.model:
        from supply_mcp import validate_models
        validate_models(targets)
        if not args.authorize:
            raise ValueError("--model 仅限国内 --authorize，未联网")
    else:
        validate_codes(targets)
    if args.quote > 1 or args.delivery > 1 or len(args.export or []) > 1:
        raise ValueError("请勿重复指定试算、时效或导出")
    if args.export and not args.quote:
        raise ValueError("--export 须配合 --quote")
    if (args.quote or args.delivery or len(targets) > 1) and not args.authorize:
        raise ValueError("批量、时效与试算仅限国内 --authorize，未联网")
    number = targets[0]
    qty = args.qty or ["1"]
    if len(qty) != 1 or not re.fullmatch(r"[1-9][0-9]{0,9}", qty[0]) or int(qty[0]) > _MAX:
        raise ValueError("--qty 仅接受一个 1 至 2147483647 的正整数")
    if args.authorize > 1 or (args.authorize and args.market not in (None, ["domestic"])):
        raise ValueError("--authorize 只可在国内模式指定一次，不得与国际站混用")
    if args.market is None or args.market == ["domestic"]:
        if args.authorize:
            from supply_oauth import lookup
            if not args.model and len(targets) == 1 and not args.quote and not args.delivery:
                return lookup(number, int(qty[0]))
            target = export_target(args.export[0]) if args.export else None
            result = lookup(targets, int(qty[0]), delivery=bool(args.delivery), quote=bool(args.quote),
                            by_model=bool(args.model))
            if target:
                export_rows(target, result)
            if args.quote:
                return {"试算摘要": _quote_summary(result), **result}
            return result
        raise ValueError("国内立创商城默认离线，未联网、未查价。"
                         "请本人按 https://www.szlcsc.com/lc_agent.html 核对官方 Agent 服务并用 --authorize 授权，"
                         "或用 supply import 导入国内核价快照。不会自动转至国际站。")
    if args.market != ["international"]:
        raise ValueError("--market 只能指定一次，请选择 domestic 或 international")
    requested = int(qty[0])
    product = _product(_fetch(_target(number)), number)
    now = datetime.now(timezone.utc)
    available = _count(product.get("quantity"), 0)
    moq = _count(product.get("moq"))
    pack = _count(product.get("order_multiple"))
    pre_sale = product.get("isPreSale")
    if pre_sale is not None and type(pre_sale) is not bool:
        raise ValueError(_BAD)
    buy = ((max(requested, moq) + pack - 1) // pack) * pack
    if buy > _MAX:
        raise ValueError("按订购倍数取整后超出可核价范围")
    shortfall = max(0, buy - available)
    tiers, unit = _prices(product.get("prices"), buy)
    warnings = ["海外 LCSC 独立报价，不能用于国内立创商城核价。未核税费、运费、交期、订单受理和到货。"]
    if shortfall:
        warnings.append("整批现货不足，期货能否订购及价格待询。")
    if pre_sale:
        warnings.append("有预售标记，需另核发货条件。")
    if unit is None:
        warnings.append("取整后未命中明确单价，请补核价格。")
    subtotal = None
    if unit is not None and not shortfall and not pre_sale:
        with localcontext() as ctx:
            ctx.prec = 40
            subtotal = format(Decimal(unit) * buy, "f")
    return dict(source_status="live", market="international", store="LCSC.COM", lcsc=number, currency=_CURRENCY,
                quoted_on=now.date().isoformat(), queried_at=now.isoformat(timespec="seconds"),
                requested=requested, available=available, moq=moq, pack=pack, buy_qty=buy,
                shortfall=shortfall, stock_status="out" if not available else "short" if shortfall else "in_stock",
                pre_sale=pre_sale, tiers=tiers, unit_price=unit, subtotal=subtotal, warnings=warnings)
