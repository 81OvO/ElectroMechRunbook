"""离线合成核价导入，覆盖同版 plan 的费用和阻塞行为。"""

from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import emr
from supply_import import read_quotes


EXAMPLES = Path(__file__).resolve().parents[1] / "examples" / "supply"
BASE = EXAMPLES / "base.json"
CODE = "0603WAF1002T5E"


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def invoke(*argv):
    buffer = StringIO()
    with redirect_stdout(buffer):
        status = emr.main([str(x) for x in argv])
    return status, json.loads(buffer.getvalue())


class TestSupplyImport(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.file = self.root / "input.json"
        self.out = self.root / "new.json"
        self.q = load(EXAMPLES / "quotes.json")[0]

    def save(self, *rows):
        self.file.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
        return self.file

    def convert(self, path, *options):
        return invoke("supply", "import", path, "--output", self.out, *options)

    def update(self, row, plan=BASE):
        status, result = self.convert(self.save(row), "--plan", plan)
        self.assertEqual(status, 0, result)
        self.assertEqual(result["plan_sha256"], sha256(self.out.read_bytes()).hexdigest())
        return invoke("plan", self.out)

    def test_three_tables_same_quote(self):
        for ext in ("json", "csv", "tsv"):
            with self.subTest(ext=ext):
                q, = read_quotes(str(EXAMPLES / ("quotes." + ext)))
                for key, value in self.q.items():
                    self.assertEqual(q[key], value)
                self.assertEqual(q["state"], "quote")
                self.assertEqual(q["valid_until"], q["quoted_on"])

    def test_header_aliases_bom_and_gb18030(self):
        text = "商品编号,厂家型号,库存,起订量,最小包装,单价（元）,来源状态,快照日期,品牌\nC001,0007,003,1,1,1.20,snapshot,2024-02-29,示例\n"
        for encoding in ("gb18030", "utf-8-sig"):
            file = self.root / "源.CSV"
            file.write_bytes(text.encode(encoding))
            q, = read_quotes(file)
            self.assertEqual((q["lcsc"], q["mpn"], q["available"], q["tiers"]),
                             ("C001", "0007", 3, [[1, 120]]))

    def test_provenance_required_and_global(self):
        file = self.root / "short.tsv"
        file.write_text("lcsc\tmoq\tpack\nC0007\t1\t2\n", encoding="utf-8")
        for args in [(), ("--quoted-on", "2026-04-16"), ("--source-status", "live")]:
            self.assertEqual(self.convert(file, *args)[0], 2)
        status, result = self.convert(file, "--source-status", "live", "--quoted-on", "2026-04-16")
        self.assertEqual(status, 0)
        self.assertTrue(result["draft"])
        offer, = load(self.out)["parts"]["C0007"]["offers"]
        self.assertIn("live 2026-04-16", offer["source"])
        self.assertIsNone(offer["available"])
        self.assertEqual(offer["tiers"], [[1, None]])
        self.assertEqual(invoke("plan", self.out)[0], 1)

    def test_update_exact_preserves_controls(self):
        before = BASE.read_bytes()
        status, result = self.update(self.q)
        self.assertEqual(status, 1)
        line, = result["用料"]
        self.assertEqual((line["本批需用"], line["需购"], line["原报单价"]), (9, 12, 24))
        self.assertIsNone(line["单价"])
        self.assertEqual(line["受阻"], ["仅报价"])
        old, new = load(BASE), load(self.out)
        self.assertEqual(BASE.read_bytes(), before)
        for data in (old, new):
            self.assertEqual(len(data["parts"][CODE].pop("offers")), 1)
        self.assertEqual(old, new)

    def test_verified_explicit_state_can_compute(self):
        status, result = self.update(dict(self.q, source_status="verified_order", state="accepted"))
        self.assertEqual(status, 0)
        self.assertEqual(result["货款合计"], 288)
        self.assertEqual(result["单套净用"]["金额"], 72)
        self.assertEqual(result["本批首次支出"]["金额"], 888)
        self.assertEqual(result["含板合计"], 1488)
        self.assertEqual(result["用料"][0]["库存批次"], [])

    def test_verified_source_alone_is_quote(self):
        status, result = self.update(dict(self.q, source_status="verified_order"))
        self.assertEqual(status, 1)
        self.assertEqual(result["用料"][0]["供货状态"], "quote")

    def test_verified_example(self):
        status, report = self.convert(EXAMPLES / "verified.json", "--plan", BASE)
        self.assertEqual(status, 0)
        self.assertEqual(report["quotes"][0]["state"], "orderable")
        code, result = invoke("plan", self.out)
        self.assertEqual(code, 0)
        self.assertEqual(result["本批首次支出"]["金额"], 888)
        self.assertEqual(result["含板合计"], 1488)

    def test_unknown_shipping_not_free(self):
        plan = load(BASE)
        plan["shipping_fen"].clear()
        path = self.root / "base.json"
        path.write_text(json.dumps(plan), encoding="utf-8")
        status, result = self.update(dict(self.q, source_status="verified_order", state="orderable"), path)
        self.assertEqual(status, 1)
        self.assertIsNone(result["本批首次支出"]["金额"])
        self.assertIsNone(result["运费合计"])

    def test_inventory_below_pack_blocks(self):
        status, result = self.update(dict(self.q, source_status="verified_order", state="orderable", available=11))
        self.assertEqual(status, 1)
        self.assertIsNone(result["货款合计"])
        self.assertIn("整包需购 12", str(result["阻塞"]))

    def test_zero_stock(self):
        q, = read_quotes(self.save(dict(self.q, available=0)))
        self.assertEqual(q["state"], "out")

    def test_missing_inventory_replaces_old(self):
        status, result = self.update(dict(self.q, available=None, source_status="verified_order", state="accepted"))
        self.assertEqual(status, 1)
        self.assertIsNone(result["用料"][0]["可供"])
        self.assertEqual(result["用料"][0]["供货状态"], "quote")

    def test_missing_tier_no_fallback(self):
        status, result = self.update(dict(self.q, source_status="verified_order", state="orderable",
                                          tiers=[[1, 35], [12, None]]))
        self.assertEqual(status, 1)
        self.assertIsNone(result["用料"][0]["原报单价"])
        self.assertIsNone(result["货款合计"])

    def test_tiers_do_not_extend_downward(self):
        q, = read_quotes(self.save(dict(self.q, tiers=[[20, 5]])))
        self.assertEqual(q["tiers"], [[1, None], [20, 5]])

    def test_sub_fen_preserved_and_blocked(self):
        self.q.pop("tiers")
        self.q.update(tiers_yuan=[[1, 0.35], [12, "0.00350"]])
        status, result = self.convert(self.save(self.q), "--plan", BASE)
        self.assertEqual(status, 0)
        q, = result["quotes"]
        self.assertEqual(q["tiers"], [[1, 35], [12, None]])
        self.assertEqual(q["original_tiers"][1], [12, "0.00350"])
        self.assertTrue(any("整数分" in w for w in result["warnings"]))
        self.assertIsNone(invoke("plan", self.out)[1]["用料"][0]["原报单价"])

    def test_small_decimal_literal_preserved(self):
        self.q.pop("tiers")
        self.q["unit_price"] = 1.23e-8
        q, = read_quotes(self.save(self.q))
        self.assertEqual(q["original_tiers"], [[1, "0.0000000123"]])
        self.assertEqual(q["tiers"], [[1, None]])

    def test_invalid_plan_does_not_fall_back_to_draft(self):
        plan = load(BASE)
        plan["unexpected"] = True
        path = self.root / "unrecognised.json"
        path.write_text(json.dumps(plan), encoding="utf-8")
        self.assertEqual(self.convert(self.save(self.q), "--plan", path)[0], 2)
        self.assertFalse(self.out.exists())

    def test_expired_date_not_extended(self):
        status, result = self.update(dict(self.q, source_status="verified_order", state="orderable",
                                          quoted_on="2026-04-12"))
        self.assertEqual(status, 1)
        self.assertIn("有效期", str(result["阻塞"]))
        self.assertEqual(result["核价日"], "2026-04-16")

    def test_no_overwrite(self):
        self.out.write_bytes(b"keep")
        self.assertEqual(self.convert(self.save(self.q))[0], 2)
        self.assertEqual(self.out.read_bytes(), b"keep")

    def test_collisions_and_unmatched_rejected(self):
        for change in (dict(mpn=CODE.lower()), dict(lcsc="C025804"), dict(quoted_on="2026-03-31")):
            self.assertEqual(self.convert(self.save(dict(self.q, **change)), "--plan", BASE)[0], 2)
            self.assertFalse(self.out.exists())

    def test_identifiers_preserve_exact_zeros(self):
        records = [dict(self.q, lcsc=c, mpn=m) for c, m in (("C07", "001"), ("C7", "01"))]
        self.assertEqual(self.convert(self.save(*records))[0], 0)
        data = load(self.out)
        self.assertEqual(set(data["parts"]), {"001", "01"})
        self.assertEqual(data["parts"]["001"]["offers"][0]["sku"], "C07")

    def test_shape_or_numeric_errors(self):
        for key, bad in {
            "lcsc": ["c01", "C１", "C1.2", "C", 1, " C01"], "mpn": [123, "", False],
            "available": [False, -1, 1.5], "pack": [0, True, "1.0"], "moq": [None, -1],
            "lead_days": [-2, True], "currency": ["USD", "EUR", None],
            "tiers": [[[1, 0]], [[1, True]], [[1, -1]], [[2, 10], [1, 2]], [[1, 9], [1, 3]], [1]],
            "source_status": ["", "received", None], "quoted_on": ["2025-02-29", "20260416"],
            "valid_until": ["2025-12-31"], "state": ["orderable", "accepted", "received"],
            "unit_fen": [12], "signature": ["untrusted"],
        }.items():
            for value in bad:
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    read_quotes(self.save(dict(self.q, **{key: value})))

    def test_reject_ambiguous_or_malformed(self):
        for text in ('[]', '{}', '[{"lcsc":"C01","lcsc":"C02"}]', '[NaN]', '[null]', '['):
            self.file.write_text(text, encoding="utf-8")
            with self.assertRaises(ValueError):
                read_quotes(self.file)
        file = self.root / "bad.csv"
        for text in ("lcsc,商品编号\nC1,C2", "lcsc,mpn\nC1", 'lcsc\n"C1', "lcsc,mpn\nC1,Q,3"):
            file.write_text(text, encoding="utf-8")
            with self.assertRaises(ValueError):
                read_quotes(file)
        with self.assertRaises(ValueError):
            read_quotes(self.save(self.q, self.q))

    def test_no_abbreviations_or_repeated_flags(self):
        for args in (("--source-status", "live"), ("--quoted-on", "2026-04-15"),
                     ("--quoted", "2026-04-16"), ("--output", self.out)):
            self.assertEqual(self.convert(self.save(self.q), *args)[0], 2)
            self.assertFalse(self.out.exists())

    def test_errors_do_not_repeat_input(self):
        marker = "REDACTION_CHECK"
        for args in (("supply", "import", marker, "--output", self.out), ("supply", marker),
                     ("supply", "import", "--bad-flag", marker)):
            status, result = invoke(*args)
            self.assertEqual(status, 2)
            self.assertNotIn(marker, str(result))


    def test_domestic_defaults_without_new_columns(self):
        for field in ("market", "store", "currency"):
            del self.q[field]
        q, = read_quotes(self.save(self.q))
        self.assertEqual((q["market"], q["store"], q["currency"]), ("domestic", "立创商城", "CNY"))

    def test_cloud_buy_qty_is_not_stock_or_moq(self):
        row = {"C编码": "C001", "推荐匹配型号": "01A", "原型号": "01A", "原C编码": "C001",
               "匹配结果": "完全匹配", "单套用量": 20, "备损量": 2, "购买数量": 100,
               "物料编码": "C999", "最小包装倍数": 2,
               "来源状态": "snapshot", "快照日期": "2026-04-16"}
        with self.assertRaises(ValueError):
            read_quotes(self.save(row))
        row["起订量"] = 4
        q, = read_quotes(self.save(row))
        self.assertEqual((q["lcsc"], q["mpn"], q["moq"], q["pack"]), ("C001", "01A", 4, 2))
        self.assertIsNone(q["available"])
        self.assertEqual(q["tiers"], [[1, None]])
        for field, value in [("匹配结果", "待确认"), ("原型号", "01B"), ("原C编码", "C1"),
                             ("库存状态", "有货"), ("起售价", 1)]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                read_quotes(self.save({**row, field: value}))
        del row["C编码"]
        with self.assertRaises(ValueError):
            read_quotes(self.save(row))

    def test_domestic_aliases_update_same_offer(self):
        row = dict(self.q, store="www.szlcsc.com", market="CN", currency="人民币")
        status, report = self.update(row)
        self.assertEqual(status, 1)
        self.assertEqual(report["运费合计"], 600)
        self.assertEqual(report["用料"][0]["店铺"], "立创商城")
        self.assertEqual(len(load(self.out)["parts"][CODE]["offers"]), 1)

    def test_reject_international_even_if_cny(self):
        for changes in (dict(market="international"), dict(store="LCSC.COM"), dict(store="www.lcsc.com"),
                        dict(store="lcsc"), dict(store="LCSC.COM 国内"), dict(store="海外"),
                        dict(market=""), dict(store=""), dict(currency="USD")):
            with self.subTest(changes=changes):
                status, _ = self.convert(self.save(dict(self.q, **changes)), "--plan", BASE)
                self.assertEqual(status, 2)
                self.assertFalse(self.out.exists())

    def test_reject_mixed_market(self):
        self.save(self.q, dict(self.q, lcsc="C001", store="LCSC.COM", currency="CNY"))
        with self.assertRaises(ValueError):
            read_quotes(self.file)
        self.assertEqual(self.convert(self.file)[0], 2)
        self.assertFalse(self.out.exists())

    def test_legacy_plan_does_not_keep_international_offers(self):
        path = self.root / "old.json"
        for store, source in (("LCSC.COM", "legacy"), ("LCSC", "legacy"), ("嘉立创", "LCSC.COM")):
            plan = load(BASE)
            offers = plan["parts"][CODE]["offers"]
            offers.append(dict(offers[0], store=store, source=source))
            plan["shipping_fen"][store] = 0
            path.write_text(json.dumps(plan), encoding="utf-8")
            self.assertEqual(self.convert(self.save(self.q), "--plan", path)[0], 2)
            self.assertFalse(self.out.exists())


    def test_domestic_store_with_foreign_source_does_not_rescue_other_store(self):
        path = self.root / "old.json"
        incoming = self.save(dict(self.q, store="嘉立创", available=0))
        plan = load(BASE)
        offer, = plan["parts"][CODE]["offers"]
        offer.update(quoted_on="2026-04-16", valid_until="2026-04-17")
        for source in ("国际站 CNY", "market=international CNY", "海外", "Overseas", "LCＳＣ．ＣＯＭ",
                       "境外站", "USD", "https://www.lcsc.com"):
            with self.subTest(source=source):
                offer["source"] = source
                path.write_text(json.dumps(plan), encoding="utf-8")
                self.assertEqual(self.convert(incoming, "--plan", path)[0], 2)
                self.assertFalse(self.out.exists())
        offer["source"] = "https://www.szlcsc.com 国内快照"
        path.write_text(json.dumps(plan), encoding="utf-8")
        self.assertEqual(self.convert(incoming, "--plan", path)[0], 0)

    def test_domestic_label_cannot_override_foreign_note(self):
        self.assertEqual(self.convert(self.save(dict(self.q, 备注="国际站折人民币")))[0], 2)
        plan = load(BASE)
        plan["source"] = "international"
        path = self.root / "old.json"
        path.write_text(json.dumps(plan), encoding="utf-8")
        self.assertEqual(self.convert(self.save(self.q), "--plan", path)[0], 2)
        self.assertFalse(self.out.exists())

