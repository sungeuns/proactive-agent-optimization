"""Public terms are a signal. Held, stale or incomplete fields are not free shipping."""

import json
import unittest

from optional import lantern_terms_adoption as lab


class MerchantTerms(unittest.TestCase):
    def setUp(self):
        self.item = lab.Item("A&B", 125000, 99500, ((3000, 100000),))

    def test_namespace_and_price_basis(self):
        raw = lab.xml(self.item, 3000, 100000)
        key = self.item.sku
        self.assertEqual(lab.read_xml(raw, key), (99500, 0))
        self.assertEqual(lab.read_xml(raw, key, use_sale=True), (99500, 3000))
        differently_prefixed = raw.replace(b"xmlns:g=", b"xmlns:mc=").replace(
            b"g:", b"mc:"
        )
        self.assertEqual(lab.read_xml(differently_prefixed, key), (99500, 0))
        self.assertEqual(lab.read_xml(lab.xml(self.item, 0), key), (99500, 0))

    def test_malformed_or_conditional_merchant_fields(self):
        raw = lab.xml(self.item, 3000, 100000)
        for bad in [
            raw.replace(lab.NS.encode(), b"https://example.invalid"),
            raw.replace(b">KR<", b">US<"),
            raw.replace(b"KRW", b"USD"),
            raw.replace(b"3000 KRW", b"0.9 KRW"),
            raw.replace(b"</item>", b"<g:shipping/></item>"),
            raw.replace(
                b"</g:shipping>", b"<g:service>express</g:service></g:shipping>"
            ),
            raw.replace(b"<g:country>KR</g:country>", b""),
        ]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                lab.read_xml(bad, self.item.sku)
        with self.assertRaises(ValueError):
            lab.read_xml(raw, "OTHER")

    def test_return_fee_membership_multiple_rates_and_currency(self):
        raw = lab.ld(self.item, 3000)
        for bad in [
            raw.replace(b"shippingDetails", b"hasMerchantReturnPolicy"),
            raw.replace(b"shippingRate", b"returnShippingFeesAmount"),
            raw.replace(b'"value":3000', b'"value":0,"value":3000'),
            raw.replace(b'"value":3000', b'"maxValue":3000'),
            raw.replace(b'"value":3000', b'"value":false'),
            raw.replace(b'"value":3000', b'"value":0.25'),
            raw.replace(b'"currency":"KRW"', b'"currency":"EUR"'),
            raw.replace(b'"shippingRate":', b'"validForMemberTier":{},"shippingRate":'),
            raw.replace(b'"shippingRate":', b'"doesNotShip":true,"shippingRate":'),
        ]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                lab.read_ld(bad, self.item.sku)

    def test_common_by_value_even_when_rules_differ(self):
        x = lab.Item("shared", 11000, 9800, ((3000, 9800), (0, 9999)))
        q = lab.predict(x)
        self.assertIsNone(q["xml_base"])
        self.assertEqual(q["ld_fixed"], (9800, 0))
        self.assertEqual(q["ld_fixed"], q["xml_fixed"])
        self.assertIsNone(lab.predict(lab.swap()[0][0][0])["ld_fixed"])

    def test_range_cannot_see_reassigned_fee(self):
        rows = lab.replay(lab.swap(), 10000)
        self.assertEqual(rows["range"]["missed_entries"], 1)
        self.assertEqual(rows["fixed"]["missed_entries"], 1)
        for mode in ["every", "possible", "fixed_version", "range_version"]:
            self.assertEqual(rows[mode]["shipping_entries"], 1)
            self.assertEqual(rows[mode]["shipping_exits"], 1)

    def test_region_order_and_no_match(self):
        raw = lab.postal_ld(lab.swap()[0][0][0])
        node = json.loads(raw)
        details = node["offers"]["shippingDetails"]
        details.reverse()
        self.assertEqual(
            lab.read_postal(json.dumps(node), "TEST", "04524"), (9900, 300)
        )
        self.assertEqual(lab.read_postal(json.dumps(node), "TEST", "63122"), (9900, 0))
        with self.assertRaises(ValueError):
            lab.read_postal(raw, "TEST", "12345")
        for bad in [
            raw.replace(b'"04524"', b"4524"),
            raw.replace(b"04524", b"63122"),
            raw.replace(b'"postalCode"', b'"addressRegion"'),
        ]:
            with self.assertRaises(ValueError):
                lab.read_postal(bad, "TEST", "04524")

    def test_cart_mismatch_blocks_candidate(self):
        group = lab.swap()[0]
        group[1] = group[1][0], (9900, 100, 10000)
        stat = lab.postal([("04524", group)], 10000)
        self.assertEqual([stat["mismatch"], stat["correct"], stat["missed"]], [1, 0, 1])

    def test_offline_and_denominators(self):
        data = lab.report()
        self.assertEqual(data, json.loads(lab.OUT.read_bytes()))
        for group, cart_count in (("single", 48), ("zones", 824)):
            stats = data["initial"][group]
            for strategy in stats["methods"].values():
                self.assertEqual(
                    strategy["exact"] + strategy["wrong"] + strategy.get("hold", 0),
                    cart_count,
                )
        self.assertEqual(
            data["initial"]["single"]["methods"]["xml_base"]["false_in"], 39
        )
        self.assertEqual(
            data["initial"]["zones"]["methods"]["xml_fixed"]["hold_within"], 78
        )
        self.assertEqual(data["follow"]["zones"]["range_version"]["carts"], 108)
        self.assertEqual(data["postal"]["zones"]["correct"], 44)

    def test_receipts_only_ground_truth(self):
        totals = []
        for store in lab.source("patrol")["stores"]:
            last = {}
            for state in store["carts"]:
                for zone, rows in state.items():
                    for sku, price, total, fee in rows:
                        old_price, old_ok = last.get((zone, sku), (None, False))
                        ok = total is not None and int(total) <= 10000
                        totals.append(
                            [
                                total is not None,
                                ok,
                                ok and not old_ok,
                                price == old_price and ok and not old_ok,
                                price == old_price and old_ok and not ok,
                            ]
                        )
                        last[zone, sku] = price, ok
        self.assertEqual(
            list(map(sum, zip(*totals, strict=True))), [824, 98, 44, 28, 28]
        )
