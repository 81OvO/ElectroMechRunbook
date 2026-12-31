"""国内单号只读详情。离线归一化，仅向本包目录核对国内商品入口。"""

from datetime import datetime
from decimal import Decimal, localcontext
import json
from pathlib import Path
import re


_INVALID = "国内商品详情无效或字段发生变化，未采用报价，请核实编号和官方返回。"
_MAX = 2_147_483_647
_CATALOG = Path(__file__).resolve().parent / "data" / "supply.json"
_HOME = "https://www.szlcsc.com/"
_ACCESSORIES = {"productCouponList", "productPromotionList", "productDiscountList", "productActivityList"}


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
    code = obj.get("code")  # 商品内部的空 code 不表示失败，也不能覆盖其他失败标记。
    if (obj.get("ok", True) is not True
            or code is not None and (type(code) not in (int, str) or code not in (200, "200", 0, "0"))
            or "success" in obj and _flag(obj["success"]) not in (True, "yes", "true", "1", "Y")
            or obj.get("isError", False) is not False
            or obj.get("error") not in (None, False, "")
            or obj.get("errors") not in (None, [])
            or obj.get("errorMessage") not in (None, "")
            or obj.get("errorCode") not in (None, 0, "0", "")):
        raise ValueError(_INVALID)


def _has_business(value, *, reference=None):
    stack = [value]
    while stack:
        obj = stack.pop()
        if isinstance(obj, dict):
            if "productCode" in obj and (reference is None or obj["productCode"] != reference):
                return True
            if obj.keys() & {"productRecord", "productVO", "productPriceList", "stockStatus",
                             "productRecordList", "product_code"}:
                return True
            stack.extend(obj.values())
        elif isinstance(obj, list):
            stack.extend(obj)
    return False


def _check_detail(result, *, batch=False):
    _check_errors(result)
    if "productVO" in result:
        if "productRecord" in result:
            raise ValueError(_INVALID)
        vo = result["productVO"]
        _check_errors(vo)
        # Normalize the one allowed subject for the existing conflict checks.
        result = dict(result)
        result.pop("productVO")
        result["productRecord"] = {k: v for k, v in vo.items() if k != "stockStatus"}
        if "stockStatus" in vo:
            if result.get("stockStatus", vo["stockStatus"]) != vo["stockStatus"]:
                raise ValueError(_INVALID)
            result["stockStatus"] = vo["stockStatus"]
        if result.get("productCode") == vo.get("productCode"):
            result.pop("productCode", None)
    item = result.get("productRecord")
    _check_errors(item)
    # 主记录及其价阶可引用同号，不能夹带第二个商品或库存主体。
    if (not isinstance(item.get("productCode"), str)
            or _has_business({k: v for k, v in item.items() if k != "productPriceList"},
                             reference=item["productCode"])
            or _has_business(item.get("productPriceList"), reference=item["productCode"])
            or _has_business(result.get("stockStatus"))):
        raise ValueError(_INVALID)
    for key, value in result.items():
        if key in ("productRecord", "stockStatus") or batch and key == "productCode":
            continue
        # 只豁免附属列表行自身的商品引用，不跳过列表内其他字段或嵌套主体。
        if key in _ACCESSORIES and isinstance(value, list):
            for row in value:
                if isinstance(row, dict) and isinstance(row.get("productCode"), str):
                    _check_errors(row)
                    row = {k: v for k, v in row.items() if k != "productCode"}
                if _has_business(row):
                    raise ValueError(_INVALID)
            continue
        if _has_business({key: value}):
            raise ValueError(_INVALID)


def _result(payload):
    _check_errors(payload)
    if any(k in payload for k in ("jsonrpc", "error", "result")):
        raise ValueError(_INVALID)
    blocks = payload.get("content")
    if isinstance(payload.get("structuredContent"), dict):
        _check_errors(payload["structuredContent"])
    if not isinstance(blocks, list) or _has_business({k: v for k, v in payload.items() if k != "content"}):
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
            if re.search("productRecord|productVO|productCode|productPriceList|stockStatus|product_code|isError|success|error", text):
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
        _check_detail(match)
        if _has_business({k: v for k, v in obj.items() if k != "result"}):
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
        _check_errors(row)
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


def normalize(payload, number, qty, queried_at, *, model=None):
    """只接受指定商品的单条 CallToolResult，拒绝外层响应和工具错误。"""
    result = _result(payload)
    if model is not None:
        item = result.get("productVO", result.get("productRecord"))
        if number is not None or not _identifier(model) or item.get("productModel") != model:
            raise ValueError(_INVALID)
        number = item.get("productCode")
    day = _request(number, qty, queried_at)
    return project(result, number, qty, queried_at, day)


def _brand(value):
    if (isinstance(value, str) and value == value.strip()
            and re.fullmatch(r"[A-Za-z0-9一-鿿][A-Za-z0-9一-鿿 ()（）&+.,®·_-]{0,95}", value)
            and ".." not in value):
        return value
    return None


def product_brand(item):
    legacy = _brand(item.get("productGradePlateName"))
    current = _brand(item.get("brandName"))
    if legacy and current and legacy != current:
        raise ValueError(_INVALID)
    return current or legacy


def _url(value):
    if isinstance(value, str) and re.fullmatch(r"https://item\.szlcsc\.com/[0-9]+\.html", value):
        return value
    return None


def delivery_date(value):
    pattern = r"(?:[0-9]{1,4}(?:-[0-9]{1,4})?(?:个工作日|工作日|天|小时|分钟)内?|当日|当天|次日|今日|明日)发货"
    return value if isinstance(value, str) and re.fullmatch(pattern, value) else None


def _adjacent(left, right, pack):
    end = left["endPurchasedNumber"]
    start = right["startPurchasedNumber"]
    # Some tables list only legal pack multiples. Never bridge a missing buyable quantity.
    return start == end + 1 or (start == end + pack and end % pack == 0)


def project(result, number, qty, queried_at, day):
    _check_errors(result)
    item = result.get("productVO", result.get("productRecord"))
    _check_errors(item)
    if item.get("productCode") != number:
        raise ValueError("国内商品编号不完全一致，拒绝采用详情。")
    stock = result.get("stockStatus", item.get("stockStatus"))
    if stock not in ("充足", "有货", "无货"):
        stock = None
    facts = {name: _quantity(item.get(name)) for name in (
        "theRatio", "convesionRatio", "minBuyNumber", "minOrderQuantity", "productMinEncapsulationNumber")}
    unit = item.get("productUnit")
    packing = item.get("productMinEncapsulationUnit")
    visible = _flag(item.get("isShowPrice"))
    show = "isShowPrice" not in item or visible in (True, "yes", "true", "1", "Y")
    unified = "productVO" in result
    prices = item.get("productPriceList")
    if unified:
        for obj in (result, *(prices if isinstance(prices, list) else [])):
            if isinstance(obj, dict) and "isShowPrice" in obj and _flag(obj["isShowPrice"]) not in (
                    True, "yes", "true", "1", "Y"):
                show = visible = False
    tiers = _tiers(prices, show)
    model = _identifier(item.get("productModel"))
    package = _identifier(item.get("encapsulationModel"))
    warnings = [
        "请用正常浏览器打开 cn_url，按 cn_query 核对国内官方单页的编号、型号、封装、现货、"
        "起订、购买数量和各档最新价格，分列原价、折扣价、运费、渠道与核价时间。禁止程序抓取，"
        "遇验证或无法访问时保留未知。",
    ]
    if model is None or package is None:
        warnings.append("型号或封装缺失或格式未识别，须人工核实，不作匹配通过。")
    if not show:
        warnings.append("价格展示标志关闭或不明，隐藏价格数值。")
    if not unified:
        warnings[:0] = [
            "库存状态不代表可售件数，未确认交期、可订或到货。",
            "数量字段按原名分列。只读详情不试算，整盘量不能替代购买倍数。",
            "未证币种、计价单位及含税口径，价档仅供核对，不计算整批金额或更新计划。",
        ]
        if not tiers or all(t["productPrice"] is None for t in tiers):
            warnings.append("未返回有效阶梯单价，请另核。")
        elif qty < tiers[0]["startPurchasedNumber"]:
            warnings.append("所需数量低于首档起点，不能套用高量报价，请另核小量价格。")
        else:
            warnings.append("实际应购量待核，未选定适用价格。")
    hot = result.get("isHot", item.get("isHot") if unified else None)
    sales = result.get("recentlySalesCount", item.get("recentlySalesCount") if unified else None)
    label = item.get("smtLabel")
    if unified:
        for key in ("smtLabel", "recentlySalesCount", "isHot", "deliveryDate"):
            if key in item and key in result and result[key] != item[key]:
                raise ValueError(_INVALID)
        label = result.get("smtLabel", label)
    url = _url(result.get("productUrl", item.get("productUrl") if unified else None))
    row = dict(
        brand=product_brand(item),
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
    if unified:
        row["deliveryDate"] = delivery_date(result.get("deliveryDate", item.get("deliveryDate")))
        missing = [name for key, name in (("smtLabel", "SMT 库别"), ("recentlySalesCount", "近期销量"),
                                          ("deliveryDate", "发货时效")) if row[key] is None]
        if missing:
            warnings.append("、".join(missing) + "未知，须另核。")
        _readonly(row, result, item)
    return row


# Only on a unified productVO. Legacy status, sales and reel size never imply stock.
_STOCK_FIELDS = ("stockNumber", "stockQuantity", "stockCount", "stock", "available")


def _available(*objects):
    counts = set()
    for obj in objects:
        for key in _STOCK_FIELDS:
            if obj.get(key) is not None:
                raw = obj[key]
                if isinstance(raw, str) and re.fullmatch("[0-9]{1,10}", raw):
                    raw = int(raw)
                counts.add(_count(raw, 0))
    if len(counts) > 1:
        raise ValueError(_INVALID)
    return next(iter(counts), None)


def _readonly(row, result, item):
    available = _available(result, item)
    moq, pack = row["minOrderQuantity"], row["theRatio"]
    for obj in (result, *(item.get("productPriceList") or [])):
        # Repeated references can confirm the subject, never override its identity or terms.
        if (obj.get("productModel", item.get("productModel")) != item.get("productModel")
                or obj.get("encapsulationModel", item.get("encapsulationModel")) != item.get("encapsulationModel")
                or _quantity(obj.get("minOrderQuantity", moq)) != moq
                or _quantity(obj.get("theRatio", pack)) != pack
                or _available(obj) not in (None, available)):
            raise ValueError(_INVALID)
    row.update(detail_format="productVO", available=available, moq=moq, pack=pack)
    warnings = row["warnings"]
    warnings.append("国内只读参考，未确认可订、受理、交期或到货。另核优惠、税费、运费与板费。")
    if available is None:
        warnings.append("现货件数未知，不由库存状态推算。")
    elif ((available > 0 and row["stock_status"] == "无货")
          or (available == 0 and row["stock_status"] in ("充足", "有货"))):
        raise ValueError(_INVALID)
    if not moq or not pack:
        warnings.append("起购量或购买倍数未知，未试算。")
        return
    first = ((moq + pack - 1) // pack) * pack
    buy = _count(((max(moq, row["requested"]) + pack - 1) // pack) * pack)
    row["buy_qty"] = buy
    if available is not None:
        row["shortfall"] = max(0, buy - available)
        if row["shortfall"]:
            warnings.append("现货不足，参考金额仅为算术比较，不能据此认定可购。")
    tiers = row["tiers"]
    if (len(tiers) < 2 or tiers[0]["startPurchasedNumber"] > first
            or any(t["productPrice"] is None for t in tiers)
            or any(not _adjacent(a, b, pack)
                   for a, b in zip(tiers, tiers[1:]))):
        warnings.append("未获从起购档连续覆盖的多档价，不能套用高量报价。")
        return
    if (available is None or any(obj.get("currency", "CNY") != "CNY"
                                 or obj.get("productUnit", "个") not in ("个", "件", "只", "颗")
                                 or obj.get("isPreSale", False) is not False
                                 for obj in (item, result, *item["productPriceList"]))):
        warnings.append("请另核现货、币种与计价单位，未试算。")
        return
    if "currency" not in item and "currency" not in result and any(
            "currency" not in tier for tier in item["productPriceList"]):
        warnings.append("未逐档标明币种，按国内站人民币 CNY 参考，实际结算币种须另核。")
    for tier in tiers:
        if (tier["startPurchasedNumber"] <= buy
                and (tier["endPurchasedNumber"] == -1 or buy <= tier["endPurchasedNumber"])):
            price = tier["productPrice"]
            with localcontext() as ctx:
                ctx.prec = 48
                subtotal = format(Decimal(price) * buy, "f")
            row.update(quote_source="readonly_tiers", currency="CNY", unit_price=price, subtotal=subtotal)
            return
    warnings.append("实际购买量无适用档，未试算。")
