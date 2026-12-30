"""国内只读详情的合成输入，绝不访问用户凭据或真实服务。"""

from decimal import Decimal
import json
import unittest
from unittest.mock import patch

from supply_detail import normalize


_CODE = "C000128"
_TIME = "2026-07-18T08:04:12+00:00"
_MARKER = "DO_NOT_ECHO"


class TestDomesticDetail(unittest.TestCase):
    def reject(self, payload, number=_CODE, qty=9, instant=_TIME):
        with self.assertRaises(ValueError) as error:
            normalize(payload, number, qty, instant)
        self.assertNotIn(_MARKER, str(error.exception))
        self.assertNotIn("https://", str(error.exception))

    def test_only_call_result(self):
        for body in (None, [], {}, 42, _MARKER, {"isError": True},
                     {"jsonrpc": "2.0", "result": {}}, {"error": _MARKER}):
            self.reject(body)


    def payload(self, *, stock="充足", **fields):
        item = dict(productCode=_CODE, productModel="DEMO-01", encapsulationModel="DEMO-0603",
                    productUnit="个", theRatio="25", minBuyNumber=2, minOrderQuantity="50",
                    productMinEncapsulationNumber=2500, productMinEncapsulationUnit="盘",
                    productUnsealVendition="yes", isShowPrice=True,
                    productPriceList=[self.price("12500", "-1", "0.0038700")])
        item.update(fields)
        inner = dict(result=dict(productRecord=item, stockStatus=stock, totalCount=1))
        return dict(content=[dict(type="text", text=json.dumps(inner, ensure_ascii=False))], isError=False)

    @staticmethod
    def price(start, end, value):
        return dict(startPurchasedNumber=start, endPurchasedNumber=end, productPrice=value)

    def read(self, *, qty=9, **fields):
        report = normalize(self.payload(**fields), _CODE, qty, _TIME)
        json.dumps(report, allow_nan=False)
        return report

    def test_only_match_still_must_be_exact(self):
        for other in ("C128", "C0000128", "C000129", "C000128A", "c000128", 128, None):
            with self.subTest(other=other):
                self.reject(self.payload(productCode=other))
        self.assertEqual(self.read()["lcsc"], "C000128")

    def test_domestic_observation(self):
        q = self.read()
        self.assertEqual((q["market"], q["source_status"], q["store"]), ("domestic", "live", "立创商城"))
        self.assertEqual((q["requested"], q["queried_at"], q["quoted_on"]), (9, _TIME, "2026-07-18"))
        self.assertEqual((q["mpn"], q["package"]), ("DEMO-01", "DEMO-0603"))
        self.assertEqual(q["productUnit"], "个")
        self.assertEqual(q["productMinEncapsulationUnit"], "盘")
        self.assertEqual(q["productUnsealVendition"], "yes")
        self.assertTrue(q["isShowPrice"])

    def test_quantity_fields_stay_separate(self):
        for ratio in (25, "25.0", "1"):
            q = self.read(theRatio=ratio)
            self.assertEqual(q["theRatio"], int(Decimal(str(ratio))))
            self.assertEqual((q["minBuyNumber"], q["minOrderQuantity"]), (2, 50))
            self.assertEqual(q["productMinEncapsulationNumber"], 2500)
            for key in ("moq", "pack", "buy_qty", "shortfall"):
                self.assertIsNone(q[key])

    def test_stock_state_never_becomes_quantity(self):
        for state in ("充足", "有货", None, _MARKER):
            q = self.read(stock=state, stockNumber=999, available=999)
            self.assertIsNone(q["available"])
            self.assertEqual(q["stock_status"], state if state in ("充足", "有货") else None)

    def test_no_small_order_at_large_price(self):
        q = self.read()
        self.assertEqual(q["tiers"], [self.price(12500, -1, "0.0038700")])
        self.assertIn("高量", str(q["warnings"]))
        for key in ("currency", "unit_price", "subtotal"):
            self.assertIsNone(q[key])

    def test_no_unproven_cost_even_at_high_quantity(self):
        for quantity in (12500, 1000000):
            q = self.read(qty=quantity)
            self.assertIsNone(q["unit_price"])
            self.assertIsNone(q["subtotal"])
            self.assertIsNone(q["currency"])

    def test_exact_json_decimal(self):
        body = self.payload()
        block, = body["content"]
        block["text"] = block["text"].replace('"0.0038700"', '0.000000032100')
        q = normalize(body, _CODE, 1, _TIME)
        self.assertEqual(q["tiers"][0]["productPrice"], "0.000000032100")

    def test_price_boundaries_and_sorting(self):
        tiers = [self.price(20, -1, 1), self.price(3, 19, 2)]
        q = self.read(productPriceList=tiers)
        self.assertEqual(q["tiers"], [self.price(3, 19, "2"), self.price(20, -1, "1")])
        for pair in ((1, 20), (2, -1), (20, 21), (1, 0), (0, 1), (21, 20)):
            with self.subTest(pair=pair):
                self.reject(self.payload(productPriceList=[tiers[0], self.price(*pair, 2)]))

    def test_no_price_no_zero(self):
        for rows in (None, [], [self.price(1, -1, None)], [self.price("1", -1, 0)]):
            q = self.read(productPriceList=rows)
            self.assertFalse(any(t["productPrice"] is not None for t in q["tiers"]))
            self.assertIsNone(q["subtotal"])
            self.assertIn("未返回有效", str(q["warnings"]))

    def test_missing_quantities_stay_unknown(self):
        q = self.read(minBuyNumber=None, minOrderQuantity=None, theRatio=None,
                      productMinEncapsulationNumber=None)
        for key in ("minBuyNumber", "minOrderQuantity", "theRatio", "productMinEncapsulationNumber"):
            self.assertIsNone(q[key])
        self.assertIsNone(q["buy_qty"])

    def test_bad_numeric_inputs(self):
        for value in (False, -1, 0, 1.3, "1.3", " 5", "５", "1e6", "NaN", 2**31, {}, []):
            self.reject(self.payload(minOrderQuantity=value))
        for value in (True, -1, "Infinity", "NaN", "1.2USD", {}, []):
            self.reject(self.payload(productPriceList=[self.price(10, -1, value)]))

    def test_malformed_or_duplicate_keys(self):
        for raw in ("", "{", "[]", _MARKER, '{"result":NaN}', '{"result":{"productRecord":[]}}',
                    '{"result":null,"result":{"productRecord":{"productCode":"C000128"}}}',
                    '{"result":{"productRecord":{"productCode":"C1","productCode":"C000128"}}}'):
            self.reject({"content": [{"type": "text", "text": raw}]})

    def test_reject_wrong_or_conflicting_envelope(self):
        self.reject(dict(self.payload(), isError=True))
        self.reject(dict(self.payload(), isError="false"))
        self.reject(dict(self.payload(), error=_MARKER))
        self.reject(dict(self.payload(), result={}))
        self.reject(dict(content=self.payload()["content"] * 2))
        self.reject(dict(content=[dict(self.payload()["content"][0], type="image")]))

    def test_no_arbitrary_response_dump(self):
        q = self.read(productModel="https://invalid.invalid/" + _MARKER,
                      encapsulationModel="../示例/" + _MARKER,
                      productMinEncapsulationUnit=_MARKER, stock=_MARKER, account=_MARKER,
                      productUnsealVendition=_MARKER, isShowPrice=_MARKER)
        self.assertNotIn(_MARKER, json.dumps(q))
        self.assertIsNone(self.read(encapsulationModel="/示例/" + _MARKER)["package"])

    def test_request_checks(self):
        for value in (0, -1, True, 2**31, 1.1, "9", None):
            self.reject(self.payload(), qty=value)
        for code in ("C-1", "C０", "C", "C1 ", "C1,C2", None):
            self.reject(self.payload(productCode=code), number=code)
        for instant in ("2026-07-18", "2026-02-29T10:00:01+00:00", "2026-07-18T12:00:00", None, _MARKER):
            self.reject(self.payload(), instant=instant)


    def test_no_price_on_explicit_non_display(self):
        for value in (False, 0, "false", "False", " NO ", "0", "N", _MARKER):
            with self.subTest(value=value):
                q = self.read(isShowPrice=value)
                self.assertIsNone(q["tiers"][0]["productPrice"])
                self.assertNotIn("0.0038700", json.dumps(q))
                self.assertIn("隐藏", str(q["warnings"]))

    def test_error_even_with_valid_record(self):
        for change in (dict(success=False), dict(success="false"), dict(success=0),
                       dict(error=_MARKER), dict(errorCode=401), dict(isError=True)):
            for path in ((), ("result",), ("result", "productRecord")):
                with self.subTest(change=change, path=path):
                    body = self.payload()
                    block, = body["content"]
                    inner = obj = json.loads(block["text"])
                    for key in path:
                        obj = obj[key]
                    obj.update(change)
                    block["text"] = json.dumps(inner)
                    self.reject(body)

    def test_unrecognised_label_is_not_a_match(self):
        q = self.read(encapsulationModel="DEMO ±2", productModel="Sample model")
        self.assertIsNone(q["mpn"])
        self.assertIsNone(q["package"])
        self.assertIn("未识别", str(q["warnings"]))

    def test_domestic_link_only_from_matching_local_catalog(self):
        home = "https://www.szlcsc.com/"
        url = "https://item.szlcsc.com/000123456789.html"
        row = dict(lcsc=_CODE, cn_query=_CODE, cn_status="identity_checked", cn_url=url)
        with patch("supply_detail._CATALOG") as catalog:
            catalog.read_text.return_value = json.dumps([row])
            report = self.read(cn_url=home)
            self.assertEqual((report["cn_url"], report["cn_query"]), (url, _CODE))
            self.assertIn("禁止程序抓取", str(report["warnings"]))
            for rows in ([], [row, row], [dict(row, lcsc="C128")], [dict(row, cn_query="C128")],
                         [dict(row, cn_status="manual_check")]):
                catalog.read_text.return_value = json.dumps(rows)
                self.assertEqual(self.read(cn_url=url)["cn_url"], home)
            for bad in ("https://item.szlcsc.com.evil.invalid/0.html", "https://item.szlcsc.com/1.html?x",
                        "http://item.szlcsc.com/1.html", "https://item.szlcsc.com/1.html#id",
                        "https://item.szlcsc.com@invalid.invalid/1.html", "https://item.szlcsc.com/../1.html"):
                catalog.read_text.return_value = json.dumps([dict(row, cn_url=bad)])
                self.assertEqual(self.read(cn_url=bad)["cn_url"], home)
            catalog.read_text.return_value = "["
            self.assertEqual(self.read()["cn_url"], home)
            catalog.read_text.side_effect = OSError(_MARKER)
            self.assertEqual(self.read()["cn_url"], home)


    def test_two_blocks_with_one_product(self):
        for extra in (None, {"type": "text", "text": _MARKER},
                      {"type": "text", "text": "https://invalid.invalid/" + _MARKER},
                      {"type": "resource_link", "uri": "https://invalid.invalid/" + _MARKER},
                      {"type": "text", "text": json.dumps({"info": _MARKER})},
                      {"type": "text", "text": "[提示] " + _MARKER}):
            with self.subTest(extra=extra):
                body = self.payload(productMinEncapsulationUnit="圆盘")
                body["content"].append(extra)
                report = normalize(body, _CODE, 9, _TIME)
                self.assertEqual(report["productMinEncapsulationUnit"], "圆盘")
                self.assertEqual(report["lcsc"], _CODE)
                self.assertNotIn(_MARKER, json.dumps(report))

    def test_second_conflicting_or_repeated_record(self):
        for extra in (self.payload()["content"][0], self.payload(productCode="C128")["content"][0],
                      {"type": "text", "text": '{"productCode":"C999"}'},
                      {"type": "text", "text": '{"success":false}'},
                      {"type": "text", "text": '{"error":"not available"}'}):
            body = self.payload()
            body["content"].append(extra)
            self.reject(body)
        self.reject(dict(self.payload(), structuredContent={"productCode": "C128"}))

