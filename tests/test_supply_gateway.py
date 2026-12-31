"""Synthetic domestic gateway shapes. No browser, network or account required."""
from contextlib import nullcontext
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import supply_cache as cache
import supply_mcp as mcp
import supply_oauth as oauth

if __package__:
    from . import test_supply_mcp as fake
else:
    import test_supply_mcp as fake


def tiers(a=24, b=32):
    return [dict(startPurchasedNumber=x, endPurchasedNumber=y, productPrice=u)
            for x, y, u in [(8, a, "0.123"), (b, 64, "0.082"), (72, -1, "0.051")]]


class GatewayTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ))
        os.environ.pop("EMR_DOMESTIC_CACHE", None)
        self.cli = cli = fake.SupplyMCP()
        self.addCleanup(cli.doCleanups)
        cli.setUp()
        del cli.metadata[mcp.QUOTE]
        for name in (mcp.DETAIL, mcp.BATCH, mcp.ALTS):
            schema = cli.metadata[name]["inputSchema"]
            del schema["required"]
            if name == mcp.BATCH:
                schema["properties"]["models"] = dict(type="array", items=dict(type="string"))
            else:
                schema["properties"]["model"] = dict(type="string")
        for row in cli.batch["items"]:
            for key in ("isHot", "recentlySalesCount", "productUrl", "stockStatus"):
                del row[key]
            old = row.pop("productRecord")
            row.update(isMro=False, productVO=dict(productCode=old["productCode"],
                       productModel=old["productModel"], brandName="虚拟厂甲", productUnit="个",
                       minOrderQuantity=8, theRatio=8, stockNumber=96, stockStatus="充足",
                       productPriceList=tiers()))
        self.item = cli.detail["productVO"]

    def quote(self, *args, rc=0):
        report = self.cli.run_supply(*fake.QUOTE, *args, rc=rc)
        self.assertNotIn(mcp.QUOTE, [name for name, _ in self.cli.calls])
        return report

    def test_pack_adjacent_and_unknowns(self):
        r = self.quote("--qty", 25)
        self.assertEqual((r["buy_qty"], r["unit_price"], r["subtotal"]), (32, "0.082", "2.624"))
        self.assertEqual((r["brand"], r["available"]), ("虚拟厂甲", 96))
        for key in ("smtLabel", "recentlySalesCount", "isHot", "deliveryDate"):
            self.assertIsNone(r[key])
        self.assertIn("CNY", str(r["warnings"]))

    def test_batch_to_plan(self):
        dest = self.cli.file
        plan = self.cli.tmp / "draft.json"
        self.quote("--lcsc", fake.D, "--export", dest)
        snapshot = json.loads(dest.read_text(encoding="utf8"))
        self.assertEqual([x["available"] for x in snapshot], [96, 96])
        self.assertEqual(snapshot[0]["tiers_yuan"], [[8, "0.123"], [32, "0.082"], [72, "0.051"]])
        self.cli.run_supply("import", dest, "--output", plan)
        for sets, expected in [(24, "5.904"), (25, "5.248"), (65, "7.344")]:
            r = self.cli.cli("plan", plan, "--estimate", "--sets", sets)
            self.assertEqual(r["首批参考小计"], expected)
            self.assertFalse(r["放行"])

    def test_missing_legal_pack_or_wrong_endpoint(self):
        for a, b in ((16, 32), (23, 31), (24, 40), (24, 24)):
            self.item["productPriceList"] = tiers(a, b)
            self.quote(rc=2)

    def test_explicit_foreign_price(self):
        self.item["productPriceList"][1]["currency"] = "USD"
        self.quote(rc=2)

    def test_optional_metadata(self):
        self.item.update(recentlySalesCount=0, smtLabel="SMT优选库", deliveryDate="2天内发货", isHot=False)
        r = self.quote()
        for key in ("smtLabel", "recentlySalesCount", "deliveryDate", "isHot"):
            self.assertEqual(r[key], self.item[key])
        self.cli.detail["deliveryDate"] = "次日发货"
        self.quote(rc=2)

    def test_brand_conflict(self):
        self.item["productGradePlateName"] = "虚拟厂乙"
        self.quote(rc=2)

    def test_private_overlap(self):
        for key in ("userName", "accountId", "mobile", "contact", "sessionId"):
            self.item[key] = self.item["brandName"]
            self.quote(rc=2)
            del self.item[key]

    def test_group_rename_and_empty(self):
        self.cli.groups.clear()
        self.cli.groups.update(mainProductCode=fake.C, international=[self.cli.alt], sameBrand=None)
        r = self.cli.run_supply(*fake.ALT)
        self.assertEqual(r["internation"][0]["lcsc"], fake.D)
        self.assertEqual(r["sameBrand"], [])
        self.assertEqual(r["domestic"], [])
        self.assertNotIn("unit_price", r["internation"][0])
        self.assertEqual([name for name, _ in self.cli.calls], [mcp.ALTS])

    def test_ambiguous_or_wrong_main(self):
        self.cli.groups.update(international=[])
        self.cli.run_supply(*fake.ALT, rc=2)
        del self.cli.groups["internation"]
        self.cli.groups.update(mainProductCode=fake.D)
        self.cli.run_supply(*fake.ALT, rc=2)

    def test_cache_mode_forbids_legacy(self):
        self.cli.metadata[mcp.DETAIL]["inputSchema"]["required"] = ["product_code"]
        self.cli.metadata[mcp.QUOTE] = fake.spec(mcp.QUOTE, "spotData")
        with patch.dict(os.environ, EMR_DOMESTIC_CACHE="synthetic"), patch.object(
                cache, "reuse", return_value=self.cli.access):
            self.quote(rc=2)
        self.cli.authorization.assert_not_called()
        self.assertEqual(self.cli.calls, [])


class CacheTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.path = self.folder / "example.dpapi"
        self.enterContext(patch.dict(os.environ, EMR_DOMESTIC_CACHE=str(self.path)))
        self.browser = self.enterContext(patch.object(oauth.os, "startfile", create=True, side_effect=AssertionError))
        self.net = self.enterContext(patch.object(oauth, "HTTPSConnection", side_effect=AssertionError))
        self.open = self.enterContext(patch.object(oauth, "_authorize", side_effect=AssertionError))
        self.addCleanup(self.browser.assert_not_called)
        self.addCleanup(self.net.assert_not_called)
        self.addCleanup(self.open.assert_not_called)

    def test_transport_blocks_other_calls(self):
        for name in (mcp.QUOTE, "synthetic_unknown"):
            with self.assertRaises(oauth._Invalid):
                oauth._exchange("/mcp", dict(method="tools/call", params=dict(name=name)), headers={})

    def test_missing_or_invalid_no_prompt(self):
        for state in (None, b"synthetic"):
            if state is not None:
                self.path.write_bytes(state)
            with self.assertRaises(ValueError):
                oauth.lookup(fake.C, 1)
            self.assertEqual(self.path.read_bytes() if self.path.exists() else None, state)

    def test_failed_refresh_no_fallback(self):
        data = dict(expires_at=0, refresh_token="synthetic", client_id="local", resource="domestic")
        exchange = Mock(side_effect=oauth._Denied)
        with patch.object(cache, "locked", return_value=nullcontext(self.path)), patch.object(
                cache, "load", return_value=data):
            with self.assertRaises(oauth._Denied):
                cache.reuse(self.path, exchange)
            self.assertEqual(exchange.call_count, 1)

    @unittest.skipUnless(os.name == "nt", "Windows DPAPI")
    def test_roundtrip_and_rotation(self):
        initial = dict(token_type="bearer", expires_in=10, access_token="syntheticA", refresh_token="syntheticB")
        refreshed = dict(initial, expires_in=7200, access_token="syntheticC", refresh_token="syntheticD")
        with cache.locked(self.path):
            cache.save(self.path, "offline", initial)
        exchange = Mock(return_value=(refreshed, None))
        for _ in range(2):
            self.assertEqual(cache.reuse(self.path, exchange), "syntheticC")
        self.assertEqual(exchange.call_count, 1)
        self.assertEqual(cache.load(self.path)["refresh_token"], "syntheticD")
        self.assertNotIn(b"synthetic", self.path.read_bytes())
        with self.assertRaises(ValueError):
            cache.initialize()
        self.assertEqual(cache.load(self.path)["access_token"], "syntheticC")

    @unittest.skipUnless(os.name == "nt", "Windows DPAPI")
    def test_expired_without_refresh_stays_closed(self):
        with cache.locked(self.path):
            cache.save(self.path, "offline", dict(token_type="bearer", expires_in=0, access_token="syntheticE"))
        with self.assertRaises(ValueError):
            oauth.lookup(fake.C, 1)
        self.assertTrue(self.path.is_file())
