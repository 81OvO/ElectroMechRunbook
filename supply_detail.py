"""国内单号只读详情。离线归一化，仅向本包目录核对国内商品入口。"""

from datetime import datetime
from decimal import Decimal
import json
from pathlib import Path
import re


_INVALID = "国内商品详情无效或字段发生变化，未采用报价，请核实编号和官方返回。"
_MAX = 2_147_483_647
_CATALOG = Path(__file__).resolve().parent / "data" / "supply.json"
_HOME = "https://www.szlcsc.com/"


def _count(value, minimum=1):
    if type(value) is not int or not minimum <= value <= _MAX:
        raise ValueError(_INVALID)
    return value


def _request(number, qty, queried_at):
    if not isinstance(number, str) or not re.fullmatch(r"C[0-9]{1,32}", number):
        raise ValueError(_INVALID)
    _count(qty)
    if not isinstance(queried_at, str):
        raise ValueError(_INVALID)
    try:
        instant = datetime.fromisoformat(queried_at)
    except ValueError:
        raise ValueError(_INVALID) from None
    if instant.isoformat(timespec="seconds") != queried_at or not queried_at.endswith("+00:00"):
        raise ValueError(_INVALID)
    return instant.date().isoformat()


def _unique(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(_INVALID)
        obj[key] = value
    return obj


def _nonfinite(value):
    raise ValueError(_INVALID)


def _entry(number):
    # 只信本包目录中已核对过的单条国内页。不得采用响应中的链接或猜测商品路径。
    try:
        rows = json.loads(_CATALOG.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique,
                          parse_constant=_nonfinite)
    except (OSError, ValueError, RecursionError):
        return _HOME
    if not isinstance(rows, list):
        return _HOME
    hits = [r for r in rows if isinstance(r, dict) and r.get("lcsc") == number]
    if len(hits) == 1:
        row = hits[0]
        url = row.get("cn_url")
        if (row.get("cn_query") == number and row.get("cn_status") == "identity_checked"
                and isinstance(url, str) and re.fullmatch(r"https://item\.szlcsc\.com/[0-9]+\.html", url)):
            return url
    return _HOME


def _check_errors(obj):
    if not isinstance(obj, dict):
        raise ValueError(_INVALID)
    if (obj.get("ok", True) is not True
            or ("code" in obj and obj["code"] not in (200, "200", 0, "0"))
            or "success" in obj and _flag(obj["success"]) not in (True, "yes", "true", "1", "Y")
            or obj.get("isError", False) is not False
            or obj.get("error") not in (None, False, "")
            or obj.get("errors") not in (None, [])
            or obj.get("errorMessage") not in (None, "")
            or obj.get("errorCode") not in (None, 0, "0", "")):
        raise ValueError(_INVALID)


def _has_business(value):
    stack = [value]
    while stack:
        obj = stack.pop()
        if isinstance(obj, dict):
            if obj.keys() & {"productRecord", "productCode", "productPriceList", "stockStatus",
                             "productRecordList", "product_code"}:
                return True
            stack.extend(obj.values())
        elif isinstance(obj, list):
            stack.extend(obj)
    return False


def _result(payload):
    _check_errors(payload)
    if any(k in payload for k in ("jsonrpc", "error", "result")):
        raise ValueError(_INVALID)
    blocks = payload.get("content")
    if isinstance(payload.get("structuredContent"), dict):
        _check_errors(payload["structuredContent"])
    if not isinstance(blocks, list) or _has_business(payload.get("structuredContent")):
        raise ValueError(_INVALID)
    match = None
    for block in blocks:
        # 附加块可能是普通文字或链接。只解析 JSON 业务对象，不回显附带信息。
        if not isinstance(block, dict):
            if _has_business(block):
                raise ValueError(_INVALID)
            continue
        _check_errors(block)
        if _has_business(block):
            raise ValueError(_INVALID)
        text = block.get("text")
        if not isinstance(text, str) or not text.lstrip().startswith(("{", "[")):
            continue
        if len(text) > 2_000_000:
            raise ValueError(_INVALID)
        try:
            obj = json.loads(text, parse_float=Decimal, parse_constant=_nonfinite, object_pairs_hook=_unique)
        except json.JSONDecodeError:
            if re.search("productRecord|productCode|isError|success|error", text):
                raise ValueError(_INVALID) from None
            continue
        except (ValueError, ArithmeticError, RecursionError):
            raise ValueError(_INVALID) from None
        if isinstance(obj, dict):
            _check_errors(obj)
            if isinstance(obj.get("result"), dict):
                _check_errors(obj["result"])
        if not _has_business(obj):
            continue
        if match is not None or block.get("type", "text") != "text":
            raise ValueError(_INVALID)
        _check_errors(obj)
        match = obj.get("result")
        _check_errors(match)
        _check_errors(match.get("productRecord"))
        if (_has_business({k: v for k, v in obj.items() if k != "result"})
                or _has_business({k: v for k, v in match.items() if k not in ("productRecord", "stockStatus")})):
            raise ValueError(_INVALID)
    if match is None:
        raise ValueError(_INVALID)
    return match


def _numeric(value):
    if type(value) is str:
        if not re.fullmatch(r"-?[0-9]{1,15}(?:\.[0-9]{1,16})?", value):
            raise ValueError(_INVALID)
    elif type(value) not in (int, Decimal):
        raise ValueError(_INVALID)
    number = Decimal(value)
    if not number.is_finite() or number.adjusted() > 14 or number.as_tuple().exponent < -16:
        raise ValueError(_INVALID)
    return number


def _quantity(value, *, end=False):
    if value is None:
        return None
    number = _numeric(value)
    if end and number == -1:
        return -1
    if number != number.to_integral_value() or not 1 <= number <= _MAX:
        raise ValueError(_INVALID)
    return int(number)


def _tiers(rows, show):
    if rows is None:
        return []
    if not isinstance(rows, list):
        raise ValueError(_INVALID)
    prices = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError(_INVALID)
        start = _quantity(row.get("startPurchasedNumber"))
        end = _quantity(row.get("endPurchasedNumber"), end=True)
        if start is None or end is None or (end != -1 and end < start):
            raise ValueError(_INVALID)
        price = row.get("productPrice") if show else None
        if price is not None:
            price = _numeric(price)
            if price < 0:
                raise ValueError(_INVALID)
            price = format(price, "f") if price else None
        prices.append(dict(startPurchasedNumber=start, endPurchasedNumber=end, productPrice=price))
    prices.sort(key=lambda r: r["startPurchasedNumber"])
    for left, right in zip(prices, prices[1:]):
        if left["endPurchasedNumber"] == -1 or left["endPurchasedNumber"] >= right["startPurchasedNumber"]:
            raise ValueError(_INVALID)
    return prices


def _identifier(value):
    # 仅取短型号和封装标识，拒绝链接、路径、长文本等非标识内容。
    if (isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9()+_.#,×-]{0,95}", value)
            and ".." not in value):
        return value
    return None


def _flag(value):
    if type(value) is bool or (type(value) is int and value in (0, 1)):
        return value
    if isinstance(value, str):
        flag = value.strip().casefold()
        if flag in ("yes", "no", "true", "false", "0", "1"):
            return flag
        if flag in ("y", "n"):
            return flag.upper()
    return None


def normalize(payload, number, qty, queried_at):
    """只接受指定商品的单条 CallToolResult，拒绝外层响应和工具错误。"""
    day = _request(number, qty, queried_at)
    result = _result(payload)
    return project(result, number, qty, queried_at, day)


def _brand(value):
    if (isinstance(value, str) and value == value.strip()
            and re.fullmatch(r"[A-Za-z0-9一-鿿][A-Za-z0-9一-鿿 ()（）&+.,®·_-]{0,95}", value)
            and ".." not in value):
        return value
    return None


def _url(value):
    if isinstance(value, str) and re.fullmatch(r"https://item\.szlcsc\.com/[0-9]+\.html", value):
        return value
    return None


def project(result, number, qty, queried_at, day):
    _check_errors(result)
    item = result["productRecord"]
    _check_errors(item)
    if item.get("productCode") != number:
        raise ValueError("国内商品编号不完全一致，拒绝采用详情。")
    stock = result.get("stockStatus")
    if stock not in ("充足", "有货", "无货"):
        stock = None
    facts = {name: _quantity(item.get(name)) for name in (
        "theRatio", "convesionRatio", "minBuyNumber", "minOrderQuantity", "productMinEncapsulationNumber")}
    unit = item.get("productUnit")
    packing = item.get("productMinEncapsulationUnit")
    visible = _flag(item.get("isShowPrice"))
    show = "isShowPrice" not in item or visible in (True, "yes", "true", "1", "Y")
    tiers = _tiers(item.get("productPriceList"), show)
    model = _identifier(item.get("productModel"))
    package = _identifier(item.get("encapsulationModel"))
    warnings = [
        "库存状态不代表可售件数，未确认交期、可订或到货。",
        "数量字段按原名分列。只读详情不试算，整盘量不能替代购买倍数。",
        "未证币种、计价单位及含税口径，价档仅供核对，不计算整批金额或更新计划。",
        "请用正常浏览器打开 cn_url，按 cn_query 核对国内官方单页的编号、型号、封装、现货、"
        "起订、购买数量和各档最新价格，分列原价、折扣价、运费、渠道与核价时间。禁止程序抓取，"
        "遇验证或无法访问时保留未知。",
    ]
    if model is None or package is None:
        warnings.append("型号或封装缺失或格式未识别，须人工核实，不作匹配通过。")
    if not show:
        warnings.append("价格展示标志关闭或不明，隐藏价格数值。")
    if not tiers or all(t["productPrice"] is None for t in tiers):
        warnings.append("未返回有效阶梯单价，请另核。")
    elif qty < tiers[0]["startPurchasedNumber"]:
        warnings.append("所需数量低于首档起点，不能套用高量报价，请另核小量价格。")
    else:
        warnings.append("实际应购量待核，未选定适用价格。")
    hot = result.get("isHot")
    sales = result.get("recentlySalesCount")
    label = item.get("smtLabel")
    url = _url(result.get("productUrl"))
    return dict(
        brand=_brand(item.get("productGradePlateName")),
        smtLabel=label if label in ("SMT基础库", "SMT扩展库", "SMT优选库") else None,
        recentlySalesCount=_count(sales, 0) if sales is not None else None,
        isHot=hot if type(hot) is bool else None,
        deliveryDate=None, channelType=None, productUrl=url,
        source_status="live", market="domestic", store="立创商城", lcsc=number,
        queried_at=queried_at, quoted_on=day, requested=qty,
        mpn=model, package=package, cn_url=url or _entry(number), cn_query=number,
        stock_status=stock, available=None, currency=None, moq=None, pack=None, buy_qty=None,
        shortfall=None, unit_price=None, subtotal=None, tiers=tiers, warnings=warnings,
        productUnit=unit if unit == "个" else None,
        productMinEncapsulationUnit=packing if packing in ("圆盘", "盘", "个", "卷", "包", "管", "盒", "袋") else None,
        productUnsealVendition=_flag(item.get("productUnsealVendition")),
        isShowPrice=visible, **facts,
    )

