"""离线目录、精确检索和小批量采购排序。所有报价均为合成输入。"""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import emr
import supply_suggest as suggest


def part(code, library="basic", group="led", package="0603"):
    return dict(lcsc=code, mpn="Demo-" + code, library=library, category="LED", group=group,
                package=package, reason="示例，须核对极性", keywords=["指示灯", "red"],
                url="https://example.invalid/" + code, library_market="Demo", reviewed_on="2026-01-01",
                cn_url="https://www.szlcsc.com/", cn_query=code, cn_status="manual_check",
                cn_package_status="pending", cn_package=None,
                cn_library="unknown", cn_reviewed_on="2026-01-01")


def offer(code, **changes):
    row = dict(lcsc=code, mpn="Demo-" + code, moq=1, pack=1, available=50, lead_days=None,
               tiers=[[1, 5], [10, 3]], quoted_on="2026-01-01", valid_until="2026-01-31",
               source_status="snapshot", state="quote")
    row.update(changes)
    return row


def search(*args):
    return suggest.run(emr._args(["supply", "suggest", *args]))


def codes(rows):
    return [row["lcsc"] for row in rows]


class SuggestTests(unittest.TestCase):
    def setUp(self):
        self.data = [part("C001", "extended"), part("C1"), part("C10", "unknown"),
                     part("C101", group="small", package="0402")]
        self.catalog = self.enterContext(patch.object(suggest, "_CATALOG"))
        self.catalog.read_text.return_value = json.dumps(self.data)

    def priced(self, *quotes, qty="3"):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "test.json"
            path.write_text(json.dumps(quotes), encoding="utf-8")
            return search("--group", "LED", "--qty", qty, "--quotes", str(path), "--as-of", "2026-01-16")

    def test_exact_leading_zero_and_group(self):
        result = search("--lcsc", "c001")
        self.assertEqual(codes(result["matches"]), ["C001"])
        self.assertEqual(codes(result["groups"]["led"]), ["C001", "C1", "C10"])
        self.assertIn("非直接替换", result["scope"])
        self.assertIsNone(result["matches"][0]["quote"])

    def test_number_not_prefix(self):
        self.assertEqual(codes(search("--query", "c1 red")["matches"]), ["C1"])
        self.assertEqual(search("--lcsc", "C0001")["total"], 0)

    def test_keyword_fields_and_limit(self):
        result = search("--query", "0603 指示灯 ReD", "--limit", "1")
        self.assertEqual(result["total"], 3)
        self.assertEqual(codes(result["matches"]), ["C001"])
        self.assertEqual(len(result["groups"]["led"]), 3)
        self.assertEqual(codes(search("--query", "demo-C101")["matches"]), ["C101"])

    def test_keyword_miss_no_fallback(self):
        result = search("--query", "LED 0805")
        self.assertEqual((result["total"], result["matches"], result["groups"]), (0, [], {}))

    def test_numeric_token_boundaries(self):
        self.catalog.read_text.return_value = json.dumps([
            dict(part("C1"), keywords=["1uF", "5V", "1k", "10"]),
            dict(part("C2"), keywords=["0.1uF", "25V", "5.1k", "100"]),
        ])
        for term in ("1uF", "5V", "1k", "10"):
            with self.subTest(term=term):
                self.assertEqual(codes(search("--query", term)["matches"]), ["C1"])
        self.assertEqual(search("--query", ".*")["total"], 0)

    def test_default_catalog_only(self):
        result = search()
        self.assertEqual(codes(result["matches"]), ["C001", "C1", "C10", "C101"])
        self.assertEqual(result["market"], "domestic")
        self.assertNotIn("example.invalid", json.dumps(result))
        for row in result["matches"]:
            self.assertEqual(row["cn_query"], row["lcsc"])
            self.assertEqual(row["cn_library"], "unknown")
            self.assertNotIn("library", row)
        self.assertEqual(result["qty"], 1)
        self.assertIsNone(result["as_of"])

    def test_international_requires_explicit_choice(self):
        result = search("--market", "international")
        self.assertEqual(result["market"], "international")
        self.assertEqual(codes(result["matches"]), ["C1", "C101", "C001", "C10"])
        self.assertNotIn("cn_url", json.dumps(result))
        self.assertNotIn("live_argv", json.dumps(result))
        self.assertNotIn("--authorize", json.dumps(result))
        with patch.object(suggest, "_read") as read, self.assertRaises(ValueError):
            search("--market", "international", "--quotes", "unused.json")
        read.assert_not_called()

    def test_each_candidate_has_only_its_own_live_args(self):
        result = search("--query", "0603 指示灯 ReD", "--qty", "009", "--limit", "1")
        self.assertEqual(result["matches"][0], result["groups"]["led"][0])
        for item in result["groups"]["led"]:
            self.assertEqual(item["live_argv"], ["emr.py", "supply", "live", "--lcsc",
                                                item["lcsc"], "--qty", "9", "--authorize"])
        self.assertEqual(search("--lcsc", "C001")["matches"][0]["live_argv"][-2], "1")
        with self.assertRaises(ValueError):
            search("--lcsc", "C001", "--authorize")

    def test_live_uses_gap_instead_of_rounded_quote(self):
        result = self.priced(offer("C001", moq=5, pack=4))
        item = next(row for row in result["matches"] if row["lcsc"] == "C001")
        self.assertEqual(item["quote"]["buy"], 8)
        self.assertEqual(item["live_argv"][-3:], ["--qty", "3", "--authorize"])

    def test_no_invalid_or_truncated_live_args(self):
        row = search("--lcsc", "C1", "--qty", "2147483648")["matches"][0]
        self.assertIsNone(row["live_argv"])
        self.assertIn("范围", row["live_note"])
        self.catalog.read_text.return_value = json.dumps([part("C" + "1" * 33)])
        self.assertIsNone(search()["matches"][0]["live_argv"])

    def test_live_dispatch_only_after_one_explicit_choice(self):
        # 替换整个授权模块，真实解析器和分派函数只会接触合成的单号查询。
        oauth = Mock()
        oauth.lookup.return_value = {"market": "domestic", "lcsc": "C001", "requested": 9}
        with patch("supply_live.getenv") as env, patch("supply_live._fetch") as overseas, \
                patch.dict("sys.modules", {"supply_oauth": oauth}):
            report, status = emr._dispatch(emr._args(
                ["supply", "suggest", "--query", "0603 red", "--qty", "9"]))
            self.assertEqual(status, 0)
            self.assertGreater(report["total"], 1)
            item = next(row for row in report["matches"] if row["lcsc"] == "C001")
            command = item["live_argv"][1:]
            with self.assertRaises(ValueError):
                emr._dispatch(emr._args(command[:-1]))
            with self.assertRaises(ValueError):
                emr._dispatch(emr._args([*command, "--market", "international"]))
            oauth.lookup.assert_not_called()
            result, status = emr._dispatch(emr._args(command))
            oauth.lookup.assert_called_once_with("C001", 9)
            self.assertEqual((result, status), (oauth.lookup.return_value, 0))
            env.assert_not_called()
            overseas.assert_not_called()

    def test_domestic_identity_overrides_overseas_label(self):
        self.data[2].update(cn_url="https://item.szlcsc.com/123.html", cn_status="identity_checked")
        self.catalog.read_text.return_value = json.dumps(self.data)
        before = search()
        self.assertEqual(before["matches"][0]["lcsc"], "C10")
        for row in self.data:
            row["library"] = "extended"
        self.catalog.read_text.return_value = json.dumps(self.data)
        self.assertEqual(before, search("--market", "domestic"))

    def test_reject_mixed_market(self):
        for change in [dict(store="LCSC.COM"), dict(market="international"), dict(currency="USD")]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.priced(offer("C1"), offer("C10", **change))

    def test_reject_bad_args(self):
        for args in [("--lcsc", "C１"), ("--lcsc", "C1x"), ("--query", " "), ("--group", ""),
                     ("--qty", "0"), ("--qty", "3.5"), ("--limit", "-1"), ("--que", "led"),
                     ("--lcsc", "C1", "--group", "led"), ("--as-of", "2026-01-01"),
                     ("--qty", "1", "--qty", "2"), ("--lcsc", "C1", "--lcsc", "C10"),
                     ("--qty", ""), ("--qty", "1" * 19), ("--quotes", "a", "--quotes", "b"),
                     ("--quotes", "unused.json", "--as-of", "2026-02-29")]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                search(*args)

    def test_reject_bad_catalog(self):
        for value in [[], {}, [part("C1"), part("C1")], [part("C1"), part("C2", package="0402")],
                      [part("C1"), part("C2", group="LED")], [part("C1", "other")], [part("C１")],
                      [dict(part("C1"), keywords="LED")], [dict(part("C1"), reason="")],
                      [dict(part("C1"), cn_query="C10")], [dict(part("C1"), cn_library="basic")],
                      [dict(part("C1"), cn_url="https://www.szlcsc.com.example.invalid/")]]:
            self.catalog.read_text.return_value = json.dumps(value)
            with self.subTest(value=value), self.assertRaises(ValueError):
                search()

    def test_catalog_error_no_echo(self):
        self.catalog.read_text.return_value = '[{"private-marker":1,"private-marker":2}]'
        with self.assertRaises(ValueError) as error:
            search()
        self.assertNotIn("private-marker", str(error.exception))

    def test_downgrade_high_moq_and_round_to_pack(self):
        result = self.priced(offer("C1", moq=11, pack=5), offer("C001"), offer("C10", pack=4))
        self.assertEqual(codes(result["matches"]), ["C001", "C10", "C1"])
        quote = result["matches"][-1]["quote"]
        self.assertEqual((quote["buy"], quote["unit_fen"], quote["amount_fen"]), (15, 3, 45))
        self.assertEqual(quote["state"], "quote")
        self.assertEqual(result["matches"], result["groups"]["led"])

    def test_short_even_after_meeting_requested_qty(self):
        result = self.priced(offer("C1", available=4, pack=5), offer("C001", moq=10))
        self.assertEqual(codes(result["matches"]), ["C10", "C001", "C1"])
        self.assertIn("库存不足", result["matches"][-1]["rank_reason"])

    def test_qty_changes_order(self):
        offers = offer("C1", moq=10), offer("C001", pack=3)
        self.assertEqual(codes(self.priced(*offers, qty="3")["matches"]), ["C001", "C10", "C1"])
        result = self.priced(*offers, qty="10")
        self.assertEqual(codes(result["matches"]), ["C1", "C10", "C001"])
        self.assertEqual(result["matches"][0]["quote"]["amount_fen"], 30)

    def test_amount_requires_stock_for_full_package(self):
        for change in [dict(available=7), dict(available=None), dict(available=8, state="out")]:
            with self.subTest(change=change):
                result = self.priced(offer("C1", moq=5, pack=4, tiers=[[1, 25]], **change))
                quote = next(row["quote"] for row in result["matches"] if row["lcsc"] == "C1")
                self.assertEqual((quote["buy"], quote["unit_fen"]), (8, 25))
                self.assertIsNone(quote["amount_fen"])
                self.assertIsNone(quote["amount_yuan"])
                self.assertIn("库存", quote["amount_reason"])

    def test_missing_or_unusable_quote(self):
        for change in [dict(mpn="different"), dict(quoted_on="2026-01-17"),
                       dict(valid_until="2026-01-15")]:
            with self.subTest(change=change):
                result = self.priced(offer("C1", **change), offer("C001"))
                self.assertEqual(codes(result["matches"]), ["C001", "C1", "C10"])
                self.assertIsNone(result["matches"][1]["quote"])

    def test_null_tier_does_not_fall_back(self):
        result = self.priced(offer("C1", tiers=[[1, 5], [3, None]]), offer("C001"))
        self.assertEqual(codes(result["matches"]), ["C001", "C1", "C10"])
        quote = result["matches"][1]["quote"]
        self.assertIsNone(quote["unit_fen"])
        self.assertIsNone(quote["amount_fen"])
        self.assertIsNone(quote["unit_yuan"])
        self.assertIsNone(quote["amount_yuan"])

    def test_out_and_unknown_inventory(self):
        result = self.priced(offer("C1", available=0, state="out"), offer("C001", available=None),
                             offer("C10", mpn="C10", available=3))
        self.assertEqual(codes(result["matches"]), ["C10", "C001", "C1"])
        self.assertIsNone(result["matches"][1]["quote"]["available"])

    def test_fractional_yuan_exact_at_pack_break(self):
        row = offer("C1", moq=5, pack=4, tiers_yuan=[[1, "0.012"], [8, "0.00375"]])
        del row["tiers"]
        hits = self.priced(row)["matches"]
        quote = next(item["quote"] for item in hits if item["lcsc"] == "C1")
        self.assertEqual((quote["buy"], quote["tier_min"]), (8, 8))
        self.assertEqual((quote["unit_yuan"], quote["amount_yuan"]), ("0.00375", "0.03000"))
        self.assertIsNone(quote["unit_fen"])
        self.assertIsNone(quote["amount_fen"])
        self.assertIn("整数分", quote["plan_note"])
        self.assertEqual(quote["state"], "quote")

    def test_fractional_fen_no_amount_when_short(self):
        for change in [dict(available=2), dict(available=None), dict(state="out")]:
            with self.subTest(change=change):
                hits = self.priced(offer("C1", tiers=[[1, "0.25"]], **change))["matches"]
                quote = next(item["quote"] for item in hits if item["lcsc"] == "C1")
                self.assertEqual(quote["unit_yuan"], "0.0025")
                self.assertIsNone(quote["amount_yuan"])
                self.assertIsNone(quote["amount_fen"])

    def test_fractional_price_no_rounding_at_large_quantity(self):
        qty = 999999999999999999
        row = offer("C1", available=qty, unit_price="999999999999999.123456789123")
        del row["tiers"]
        quote = self.priced(row, qty=str(qty))["matches"][0]["quote"]
        self.assertEqual(quote["amount_yuan"], "999999999999999122456789123000000.876543210877")

    def test_uncovered_tier_no_price(self):
        hits = self.priced(offer("C1", tiers=[[4, "0.3"]]))["matches"]
        quote = next(item["quote"] for item in hits if item["lcsc"] == "C1")
        self.assertIsNone(quote["tier_min"])
        self.assertIsNone(quote["unit_yuan"])
        self.assertIsNone(quote["amount_yuan"])

    def test_read_import_table(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "table.json"
            path.write_text(json.dumps([offer("C001"), offer("C00001")]), encoding="utf-8")
            result = search("--quotes", str(path), "--as-of", "2026-01-31")
            self.assertEqual(codes(result["matches"]), ["C001", "C1", "C10", "C101"])
            self.assertIsNone(result["matches"][1]["quote"])
            path.write_text("not-json", encoding="utf-8")
            with self.assertRaises(ValueError) as error:
                search("--quotes", str(path))
            self.assertNotIn(tmp, str(error.exception))


class CatalogTests(unittest.TestCase):
    def test_installed_pool(self):
        result = search()
        self.assertGreater(result["total"], 0)
        self.assertTrue(any(len(group) > 1 for group in result["groups"].values()))
        for row in result["matches"]:
            self.assertEqual(search("--lcsc", row["lcsc"])["matches"], [row])
            self.assertIn(row, result["groups"][row["group"]])
            self.assertEqual(row["cn_query"], row["lcsc"])
            self.assertEqual(row["cn_package_status"] == "pending", row["cn_package"] is None)
            self.assertNotIn("library_market", row)
