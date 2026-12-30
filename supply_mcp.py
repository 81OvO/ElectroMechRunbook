"""国内 MCP 工具的业务校验和白名单投影。仅传递校验过的字段。"""

from contextlib import contextmanager
from contextvars import ContextVar
import csv
from datetime import datetime
from decimal import Decimal, localcontext
import io
import json
from pathlib import Path, PureWindowsPath
import re

from supply_detail import (_MAX, _brand, _check_errors, _identifier, _nonfinite, _numeric,
                           _quantity, _unique, _url, project)


class Rejected(Exception):
    """只承载程序构造的拒收理由。"""


def check(condition, reason="国内工具响应格式或状态异常"):
    if not condition:
        raise Rejected(reason)


def _code(code):
    return type(code) is str and re.fullmatch("C[0-9]{1,32}", code)


def validate_codes(codes):
    if (not isinstance(codes, list) or not 1 <= len(codes) <= 10
            or not all(_code(c) for c in codes)
            or len({int(c[1:]) for c in codes}) != len(codes)):
        raise ValueError("--lcsc 须为 1 至 10 个大写 C 加 1 至 32 位数字，拒绝重复或仅前导零不同")


DETAIL = "get_component_detail"
BATCH = "get_component_details_list"
MATCH = "match_components"
ALTS = "find_alternatives"
QUOTE = "get_spot_pre_order_url"
_ARGS = {DETAIL: "product_code", BATCH: "product_codes", MATCH: "querys",
         ALTS: "product_code", QUOTE: "spotData"}


def check_tool(spec, limit):
    name = spec["name"]
    hints = spec["annotations"]
    check(hints.get("readOnlyHint") is (name != QUOTE))
    check(hints.get("destructiveHint", None if name == QUOTE else False) is False)
    schema = spec["inputSchema"]
    arg = _ARGS[name]
    check(schema.get("type") == "object" and schema.get("required") == [arg])
    field = schema["properties"][arg]
    check(field.get("type") == ("string" if arg == "product_code" else "array"))
    if "items" in field:
        check(field["items"].get("type") == ("object" if name == QUOTE else "string"))
    if name == ALTS and limit is not None:
        check(schema["properties"]["limit"].get("type") in ("integer", "number"))


def _business(payload, *, quote=False):
    try:
        return _project_business(payload, quote)
    except (LookupError, ValueError, AttributeError, TypeError, RecursionError, ArithmeticError):
        pass
    # JSONDecodeError.doc 等可能携带整段响应，不保留异常链。
    raise Rejected("国内工具响应校验失败")


def _project_business(payload, quote):
    # 新工具只接受首块业务和可选的版本块。绝不复制服务端提示。
    check(isinstance(payload, dict) and not payload.keys() & {"structuredContent", "result", "error", "jsonrpc"})
    if quote and payload.get("code") in (402, "402") and not payload.get("content"):
        raise Rejected("试算被拒（402），请核对购买倍数和起购量")
    blocks = payload["content"]
    check(isinstance(blocks, list) and 1 <= len(blocks) <= 2)
    block = blocks[0]
    check(block.get("type", "text") == "text")
    text = block["text"]
    check(type(text) is str and len(text) <= 2_000_000)
    obj = json.loads(text, object_pairs_hook=_unique, parse_float=Decimal, parse_constant=_nonfinite)
    check(isinstance(obj, dict))
    if quote and (obj.get("code") in (402, "402") or payload.get("code") in (402, "402")):
        for key in ("message", "msg", "errorMessage", "error"):
            message = obj.get(key)
            match = isinstance(message, str) and re.search(r"必须以\s*([1-9][0-9]{0,9})\s*的倍数", message)
            if match and int(match[1]) <= _MAX:
                reason = f"试算被拒（402），须按 {int(match[1])} 的倍数购买，请核对"
                safe_projection(reason, payload)
                raise Rejected(reason)
        raise Rejected("试算被拒（402），请核对购买倍数和起购量")
    _check_errors(payload)
    _check_errors(block)
    _check_errors(obj)
    if quote:
        check(type(obj.get("code")) is int and obj["code"] == 200 and obj.get("ok") is True)
    if len(blocks) == 2:
        extra = blocks[1]
        _check_errors(extra)
        check(extra.get("type", "text") == "text")
        version = json.loads(extra["text"], object_pairs_hook=_unique, parse_constant=_nonfinite)
        check(isinstance(version, dict) and version.keys() <= {"latestSkillVersion", "skillPackageUrl"})
    result = obj["result"]
    if isinstance(result, dict):
        _check_errors(result)
    if quote:
        projected = _prices(result)
        safe_projection(projected, payload)
        return projected
    return result


_MISMATCH = "国内商品编号或数量不匹配，拒绝采用"
_SENSITIVE = re.compile("pcurl|linkkey|urlsign", re.I)


_VISIBLE = ContextVar("visible", default="")


@contextmanager
def protect_rows(rows):
    # 只带入先前已投影内容，防止服务端把本次需丢弃的值同时放进其他工具字段。
    token = _VISIBLE.set(json.dumps(rows, ensure_ascii=False))
    try:
        yield
    finally:
        _VISIBLE.reset(token)


def safe_projection(output, payload):
    """响应若将保密值复制到其他可显字段，一并拒收。"""
    rendered = json.dumps(output, ensure_ascii=False, allow_nan=False)
    rendered += _VISIBLE.get()
    check(not _SENSITIVE.search(rendered))
    stack = [payload]
    while stack:
        obj = stack.pop()
        if isinstance(obj, dict):
            for key, value in obj.items():
                if _SENSITIVE.fullmatch(key) and isinstance(value, str) and value:
                    check(value not in rendered)
                if key == "text" and isinstance(value, str) and value.lstrip().startswith(("{", "[")):
                    try:
                        stack.append(json.loads(value, object_pairs_hook=_unique, parse_float=Decimal))
                    except json.JSONDecodeError:
                        check(not _SENSITIVE.search(value))
                elif isinstance(value, (list, dict)):
                    stack.append(value)
        elif isinstance(obj, list):
            stack.extend(obj)


def batch(payload, codes, qty, at):
    result = _business(payload)
    check(not result.get("missingProductCodes") and not result.get("failedProductCodes"),
          "国内批量详情有缺失或失败，拒绝整批试算")
    items = result["items"]
    check(isinstance(items, list) and len(items) == len(codes), _MISMATCH)
    rows = {}
    for item in items:
        code = item["productRecord"]["productCode"]
        check(code in codes and code not in rows and item.get("productCode", code) == code, _MISMATCH)
        rows[code] = project(item, code, qty, at, at[:10])
    return [rows[c] for c in codes]


def delivery(payload, rows):
    matches = _business(payload)
    check(isinstance(matches, list) and len(matches) == len(rows), _MISMATCH)
    remaining = {r["lcsc"]: r for r in rows}
    for match in matches:
        _check_errors(match)
        code = match["query"]
        item = match["matchedProduct"]
        _check_errors(item)
        check(match.get("matchedBy") == "code" and code in remaining and item.get("productCode") == code,
              "发货查询未按编号精确匹配，拒绝采用")
        row = remaining.pop(code)
        date = item.get("deliveryDate")
        channel = item.get("channelType", match.get("channelType"))
        if isinstance(date, str) and re.fullmatch(r"(?:[0-9]{1,4}(?:-[0-9]{1,4})?(?:个工作日|工作日|天|小时|分钟)内?|当日|当天|次日|今日|明日)发货", date):
            row["deliveryDate"] = date
        else:
            row["warnings"].append("未识别发货时效，须另核。")
        if channel in ("self", "third", "thirdParty"):
            row["channelType"] = channel


def spot(rows):
    data = []
    for row in rows:
        check(row["stock_status"] in ("充足", "有货"), "国内无货或库存待核，未发起试算")
        moq, pack = row["minOrderQuantity"], row["theRatio"]
        check(moq and pack, "起购量或购买倍数待核，未发起试算")
        buy = ((max(moq, row["requested"]) + pack - 1) // pack) * pack
        check(buy <= _MAX, "倍数取整后超过可试算范围")
        row.update(moq=moq, pack=pack, buy_qty=buy)
        data.append(dict(productCode=row["lcsc"], purchaseNumber=buy))
    return {"spotData": data}


def _expiry(value):
    if type(value) is int and 0 < value < 10**16:
        return value
    check(type(value) is str)
    if re.fullmatch("[0-9]{1,16}", value) and int(value) > 0:
        return value
    check(re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}[ T][0-9]{2}:[0-9]{2}(?::[0-9]{2}(?:\.[0-9]{1,6})?)?(?:Z|[+-][0-9]{2}:[0-9]{2})?", value))
    datetime.fromisoformat(value)
    return value


def _amount(raw):
    price = _numeric(raw)
    check(price > 0 and price.as_tuple().exponent >= -12, "试算价格无效或精度超过快照范围")
    return format(price, "f")


class QuoteRows(dict):
    """只含公开字段的投影，避免对原始响应做二次传递。"""


def parse_quote(payload):
    return _business(payload, quote=True)


def _prices(result):
    expiry = _expiry(result["expireTime"])
    items = result["quoteList"]
    check(isinstance(items, list) and 1 <= len(items) <= 10, _MISMATCH)
    quotes = QuoteRows()
    for item in items:
        _check_errors(item)
        code = item["productCode"]
        check(_code(code) and code not in quotes, _MISMATCH)
        quantity = _quantity(item["productOrderNumber"])
        check(quantity, _MISMATCH)
        discount = item.get("productDiscountPrice")
        quotes[code] = dict(productOrderNumber=quantity, expireTime=expiry,
                            productConsultPrice=_amount(item["productConsultPrice"]),
                            productDiscountPrice=_amount(discount) if discount is not None else None)
    return quotes


def apply_quote(quotes, rows):
    check(len(quotes) == len(rows), _MISMATCH)
    for row in rows:
        quote = quotes.get(row["lcsc"])
        buy = row["buy_qty"]
        check(quote and quote["productOrderNumber"] == buy, _MISMATCH)
        row.update(quote, currency="CNY")
        with localcontext() as context:
            context.prec = 40
            for key, field in (("consult_subtotal", "productConsultPrice"), ("discount_subtotal", "productDiscountPrice")):
                row[key] = format(Decimal(quote[field]) * buy, "f") if quote[field] is not None else None
        row.update(unit_price=row["productConsultPrice"], subtotal=row["consult_subtotal"])
        row["warnings"] = ["只适用于试算件数，原咨询价与折扣价分列，不含全单运费与板费。"
                           "另核有效期与税费。未下单，未确认可订、受理、交期或到货。"] + [
            w for w in row["warnings"] if "须人工核实" in w or "发货时效" in w]


def alternatives(payload, code, at):
    result = _business(payload)
    report = dict(market="domestic", source_status="live", lcsc=code, queried_at=at,
                  warnings=["替代结论仅供工程验证，须逐项核引脚/额定值/保护。封装相同也不能直接替换。"])
    for key in ("domestic", "internation", "sameBrand"):
        group = result[key]
        check(isinstance(group, list))
        report[key] = []
        for candidate in group:
            _check_errors(candidate)
            item = candidate["productVO"]
            _check_errors(item)
            number = item["productCode"]
            check(candidate.get("mainProductCode") == code and _code(number) and number != code, _MISMATCH)
            score = _numeric(candidate["simScore"])
            check(0 <= score <= 100)
            stock = item.get("stockStatus")
            labels = candidate.get("subLabel") or []
            check(isinstance(labels, list))
            report[key].append(dict(
                lcsc=number, mpn=_identifier(item.get("productModel")),
                brand=_brand(item.get("productGradePlateName")), package=_identifier(item.get("encapsulationModel")),
                stock_status=stock if stock in ("充足", "有货", "无货") else None,
                moq=_quantity(item.get("minOrderQuantity")), pack=_quantity(item.get("theRatio")),
                subLabel=["封装相同"] if "封装相同" in labels else [], simScore=format(score, "f"),
                productUrl=_url(candidate.get("productUrl"))))
    return report


def export_target(name):
    path = Path(name)
    win = PureWindowsPath(name)
    if (path.suffix.lower() not in (".csv", ".json") or name.replace("\\", "/").startswith("//")
            or ":" in name[len(win.drive):] or any(
                re.fullmatch(r"(?:CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[0-9¹²³])",
                             p.split(".", 1)[0].rstrip(), re.I) for p in win.parts)
            or not path.parent.is_dir() or path.exists() or path.is_symlink()):
        raise ValueError("--export 须为新的本地普通 .json 或 .csv 文件，拒绝覆盖")
    return path


def export_rows(path, report):
    import supply_import as importer
    rows = []
    for item in report.get("items", [report]):
        qty = item["buy_qty"]
        if not item["mpn"]:
            raise ValueError("请先核对完整型号，未导出")
        tiers = [[qty, item["productConsultPrice"]], [qty + 1, None]]
        rows.append(dict(lcsc=item["lcsc"], mpn=item["mpn"], market="domestic", store="立创商城",
                         source_status="live", currency="CNY", state="quote", quoted_on=item["quoted_on"],
                         moq=item["moq"], pack=item["pack"], tiers_yuan=tiers,
                         备注=f"仅 {qty} 件原咨询价，折扣单价 {item['productDiscountPrice'] or '待核'}，到期字段 {item['expireTime']}"))
    # 导出前走一遍既有比较草案校验。同店同型号多货号等冲突应分开处理。
    try:
        quotes = [importer._quote(row, None, None) for row in rows]
        draft = importer._draft(quotes)
        importer._merge(draft, quotes, "0" * 64)
        importer._verify(draft)
    except ValueError:
        raise ValueError("快照不能直接导入，请核对型号、包装，同店同型号不同货号请分开试算") from None
    if path.suffix.lower() == ".json":
        data = (json.dumps(rows, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    else:
        out = io.StringIO(newline="")
        writer = csv.DictWriter(out, fieldnames=rows[0])
        writer.writeheader()
        for row in rows:
            writer.writerow(dict(row, tiers_yuan=json.dumps(row["tiers_yuan"])))
        data = out.getvalue().encode("utf-8-sig")
    try:
        with path.open("xb") as stream:
            stream.write(data)
    except OSError:
        raise ValueError("无法新建快照，拒绝覆盖，请核对目录及权限") from None

