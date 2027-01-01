"""Compare public promotion inputs, the source-side projection and separate cart controls."""

import json
import unittest
from copy import deepcopy

from optional.promo_adapter import AT, HOLD, OUT, START, audit, project
from tools.perks import render
from tools.promo_import import convert


class PromoAdapterTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.main = json.loads(OUT.read_bytes())
        cls.seoul = json.loads(HOLD.read_bytes())
        cls.rows = cls.main["rows"]
        cls.extra = cls.seoul["rows"]

    def test_clean_replay(self):
        for data, holdout, n, carts, accepted, qualified in [
            (self.main, False, 32, 38, 10, ["edited", "free", "percent"]),
            (self.seoul, True, 7, 10, 5, ["free", "rule_restored", "whole_cross"]),
        ]:
            report = audit(data, seoul=holdout)
            self.assertEqual((report["promotions"], report["carts"]), (n, carts))
            self.assertEqual(len(report["accepted"]), accepted)
            self.assertEqual(report["qualified"], qualified)
            self.assertEqual(data["orders"], 0)

    def test_delivery_condition_requires_both_inputs(self):
        for name, total, effective in [
            ("base", 110000, False),
            ("free", 95000, True),
            ("rule_changed", 110000, False),
            ("rule_restored", 95000, True),
        ]:
            row = self.extra[name]
            self.assertEqual(row["promo"], self.extra["base"]["promo"])
            self.assertEqual(row["cart"]["total"], total)
            self.assertIs(project(row)["coupons"][0]["free"], effective)

    def test_fraction_crosses_ceiling(self):
        a, b = self.extra["fraction_cross"], self.extra["whole_cross"]
        self.assertEqual(a["promo"], b["promo"])
        self.assertEqual(a["promo"]["attributes"]["percentOff"], "23")
        self.assertEqual((a["cart"]["total"], b["cart"]["total"]), (100250, 99700))
        self.assertIsNone(project(a))
        self.assertEqual(project(b)["coupons"][0]["amount"], 23)

    def test_quantity_semantics(self):
        for name, amount in (
            ("base", 205000),
            ("fixed_product", 190000),
            ("qty_limit", 205000),
        ):
            row = self.rows[name]
            self.assertEqual(row["promo"], self.rows["base"]["promo"])
            self.assertEqual(row["pair"]["total"], amount)
        self.assertEqual(self.extra["max_cross"]["cart"]["status"], "ready")
        self.assertEqual(self.extra["max_cross"]["pair"]["status"], "coupon_rejected")

    def test_support_flag_not_public_approval(self):
        for name in (
            "account",
            "sale",
            "spent",
            "global_cap",
            "person",
            "withdrawn",
            "draft",
            "stackable",
        ):
            row = self.rows[name]
            self.assertEqual(row["promo"], self.rows["base"]["promo"])
            self.assertIs(row["support"], name not in ("account", "sale"))
            self.assertIsNone(project(row))
        for name in ("us", "gb", "sg", "other", "excluded", "mixed", "all", "maximum"):
            self.assertIsNone(project(self.rows[name]))
        self.assertFalse(self.rows["sg"]["country_supported"])

    def test_public_import_agrees_on_supported_shipping_only(self):
        # "unrestricted" is asserted only AFTER the independent source-side
        # checks. A promotion alone is not sufficient to construct this flag.
        converted = 0
        for rows in (self.rows, self.extra):
            for row in rows.values():
                local = project(row)
                if local is None:
                    continue
                source = row["source"]
                grant = {
                    "public_approved": True,
                    "sku": "LAMP",
                    "item": "gla_10",
                    "language": "en",
                    "window": {"startTime": START, "endTime": source["expires"]},
                    "approved": {"gla_16": "save10"},
                }
                snapshot = {
                    "sku": "LAMP",
                    "item": "gla_10",
                    **{k: source[k] for k in ("price", "shipping", "threshold")},
                    "rule": "after_discount_or_coupon"
                    if source["method"] == "either"
                    else "min_amount",
                    "rows": [
                        {
                            "promotion": row["promo"],
                            "free": source["free"],
                            "unrestricted": True,
                        }
                    ],
                }
                if source["kind"] == "percent":
                    with self.assertRaises(ValueError):
                        convert(grant, snapshot, AT)
                    percentage = int(source["amount"])
                    for invalid in (percentage - 1, percentage - 0.5):
                        snapshot["rows"][0]["native_percent"] = invalid
                        with self.assertRaises(ValueError):
                            convert(grant, snapshot, AT)
                    snapshot["rows"][0]["native_percent"] = percentage
                if source["method"] != "either":
                    with self.assertRaises(ValueError):
                        convert(grant, snapshot, AT)
                    continue
                self.assertEqual(convert(grant, snapshot, AT), local)
                converted += 1
        self.assertEqual(converted, 14)

    def test_dates_are_not_invertible(self):
        for left, right in (("unset", "derived"), ("ended", "one_second")):
            a, b = self.rows[left], self.rows[right]
            self.assertEqual(a["promo"], b["promo"])
            self.assertNotEqual(a["source"]["expires"], b["source"]["expires"])
            self.assertIsNone(project(a))
        self.assertEqual(project(self.rows["base"]), project(self.extra["base"]))
        self.assertNotEqual(project(self.rows["base"]), project(self.rows["deadline"]))

    def test_no_cart_or_internal_fields_in_notice(self):
        for rows in (self.rows, self.extra):
            for row in rows.values():
                doc = project(row)
                stripped = {
                    k: v for k, v in row.items() if k not in ("cart", "pair", "other")
                }
                self.assertEqual(project(stripped), doc)
                if doc:
                    body = render(doc, True)
                    for key in (
                        "@",
                        "gla_",
                        "usage_limit",
                        "per_user",
                        "quantity_limit",
                        "country_supported",
                    ):
                        self.assertNotIn(key, body)

    def test_reject_untrusted_mutations(self):
        cases = [
            (["source", "approved"], 1),
            (["source", "free"], 1),
            (["source", "expires"], None),
            (["source", "minimum"], True),
            (["source", "amount"], "15000.00"),
            (["source", "method"], "unknown"),
            (["offers", "LAMP", "offerId"], "gla_11"),
            (["promo", "promotionId"], "gla_99"),
            (["promo", "targetCountry"], "US"),
            (["promo", "attributes", "itemIdInclusion"], ["gla_11"]),
            (["promo", "attributes", "genericRedemptionCode"], "unknown"),
            (["promo", "attributes", "moneyOffAmount", "amountMicros"], "15000000001"),
            (["promo", "attributes", "moneyOffAmount", "currencyCode"], "USD"),
            (["promo", "attributes", "minimumPurchaseQuantity"], "2"),
            (
                ["promo", "attributes", "promotionEffectiveTimePeriod", "endTime"],
                "2030-01-02T10:02:04+00:00",
            ),
        ]
        for path, value in cases:
            sample = deepcopy(self.main)
            entry = sample["rows"]["base"]
            target = entry
            for part in path[:-1]:
                target = target[part]
            target[path[-1]] = value
            with self.subTest(path=path):
                self.assertIsNone(project(entry))
                with self.assertRaises(ValueError):
                    audit(sample)
