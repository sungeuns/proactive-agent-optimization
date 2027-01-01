"""Reconcile the captured public estimates against independent no-coupon KR guest carts."""

import json
import unittest
from copy import deepcopy

from optional.parcel_woo import COMPARE, FIRST, REPORT, grade


class ParcelWoo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.stores = [json.loads(p.read_bytes()) for p in (REPORT, FIRST, COMPARE)]
        cls.original = cls.stores[0]["samples"]
        cls.first = cls.stores[1]["samples"]
        cls.last = cls.stores[2]["samples"]

    def test_unchanged_cart_results_across_three_installs(self):
        for report in self.stores:
            gradebook = grade(report)
            self.assertEqual(len(report["samples"]), 33)
            self.assertEqual(
                [
                    gradebook[k]
                    for k in ("carts", "choices", "valid", "within", "alternative_only")
                ],
                [66, 67, 59, 26, 4],
            )
            for name, obs in report["samples"].items():
                base = self.original[name]
                self.assertEqual(base["carts"], obs["carts"])
                self.assertEqual(base["public"]["view"], obs["public"]["view"])
                self.assertEqual(
                    {k: v for k, v in base["spec"].items() if k != "sale"},
                    {k: v for k, v in obs["spec"].items() if k != "sale"},
                )

    def test_projection_errors_and_unanswered_cases(self):
        final = grade(self.stores[-1])["methods"]

        def scores(k):
            return [
                final[k][m]
                for m in (
                    "answers",
                    "exact",
                    "within",
                    "false_positive",
                    "miss",
                    "abstain_valid",
                )
            ]

        self.assertEqual(scores("item"), [64, 18, 26, 34, 0, 0])
        self.assertEqual(scores("generic"), [58, 38, 25, 17, 1, 0])
        self.assertEqual(scores("estimate"), [30, 28, 14, 2, 0, 12])
        self.assertEqual(
            final["estimate"]["wrong"],
            [["cart_fee", loc, 98000, 103000] for loc in ("ordinary", "special")],
        )
        self.assertEqual(grade(self.stores[1])["methods"]["estimate"]["answers"], 32)

    def test_transition_without_product_edit(self):
        for before, after in [
            ("price_drop", "shipping_drop"),
            ("sale_paid", "sale_free"),
        ]:
            prev, current = self.last[before], self.last[after]
            self.assertEqual(prev["public"]["view"], current["public"]["view"])
            self.assertFalse(current["write"]["product_saved"])
            for loc in current["carts"]:
                self.assertEqual(prev["carts"][loc]["auto"]["price"], 101000)
                self.assertEqual(current["carts"][loc]["auto"]["price"], 97000)
        self.assertEqual(
            self.last["below_by_one"]["public"]["delivery"]["total"], 100999
        )
        self.assertEqual(self.last["at_budget"]["public"]["delivery"]["total"], 100000)
        self.assertEqual(
            self.last["over_by_one"]["public"]["delivery"]["total"], 100001
        )

    def test_false_zero_delivery(self):
        for key in ("threshold_unmet", "no_shipping"):
            case = self.last[key]
            auto = case["carts"]["ordinary"]["auto"]
            self.assertEqual(auto["price"], 97000)
            self.assertEqual(auto["rates"], [])
            self.assertIsNone(auto["selected"])
            self.assertFalse(case["public"]["delivery"])
        self.assertTrue(
            self.last["threshold_unmet"]["carts"]["ordinary"]["auto"]["calculated"]
        )
        self.assertFalse(
            self.last["no_shipping"]["carts"]["ordinary"]["auto"]["needs_shipping"]
        )
        self.assertEqual(self.last["out_of_stock"]["carts"]["ordinary"]["status"], 400)

    def test_default_rate_need_not_be_cheapest(self):
        for case, auto, cheapest in [
            ("free_visible_last", 101500, 97000),
            ("two_paid", 101500, 100000),
            ("both_cheap", 100000, 98000),
        ]:
            offers = self.last[case]["carts"]["ordinary"]
            self.assertEqual(offers["auto"]["price"], auto)
            self.assertEqual(min(s["price"] for s in offers["trials"]), cheapest)
        self.assertEqual(
            self.last["free_visible_first"]["carts"]["ordinary"]["auto"]["price"], 97000
        )
        self.assertEqual(self.last["free_hidden"]["public"]["delivery"]["total"], 97000)

    def test_exceptions_and_invalid_seller_assertion(self):
        for key, expected in [
            ("postal_more", [98000, 101500]),
            ("postal_less", [101500, 98000]),
            ("rate_hook", [98000, 103000]),
            ("tax", [107800, 107800]),
            ("class_extra", [102000, 102000]),
        ]:
            case = self.last[key]
            self.assertEqual(
                [cart["auto"]["price"] for cart in case["carts"].values()], expected
            )
            self.assertFalse(case["public"]["delivery"])
        self.assertFalse(
            self.last["postal_block"]["carts"]["special"]["auto"]["selected"]
        )
        public = self.last["pack_fee"]
        hidden = self.last["cart_fee"]
        self.assertFalse(public["public"]["delivery"])
        self.assertEqual(hidden["public"]["delivery"]["total"], 98000)
        self.assertEqual(public["carts"], hidden["carts"])
        self.assertEqual(hidden["carts"]["ordinary"]["auto"]["fees"], 5000)

    def test_near_sale_start_and_end_without_writes(self):
        pre = self.first["future"]
        after = self.first["future_live"]
        self.assertEqual(pre["public"]["delivery"]["total"], 100000)
        self.assertGreater(pre["public"]["delivery"]["until"], after["end"] / 1000)
        self.assertFalse(self.last["future"]["public"]["delivery"])
        self.assertEqual(
            self.last["future_live"]["public"]["delivery"]["total"], 100999
        )
        for name in ("future_live", "sale_ended"):
            self.assertIsNone(self.last[name]["write"])
        old, new = (
            self.last["sale_free"]["public"],
            self.last["sale_replaced"]["public"],
        )
        self.assertEqual(old["view"], new["view"])
        self.assertNotEqual(old["delivery"]["sale_from"], new["delivery"]["sale_from"])
        self.assertEqual(new["delivery"]["until"], new["to"])
        self.assertEqual(self.last["sale_ended"]["public"]["stored"], 97000)
        self.assertEqual(self.last["sale_ended"]["public"]["delivery"]["total"], 125000)

    def test_replay_rejects_inconsistent_records(self):
        for mode in ("tax", "selection", "nonce", "expiry", "sku"):
            data = deepcopy(self.stores[-1])
            obs = data["samples"]["sale_replaced"]
            auto = obs["carts"]["ordinary"]["auto"]
            quote = obs["public"]["delivery"]
            if mode == "tax":
                auto["tax"] += 100
            elif mode == "selection":
                auto["selected"] = "different"
            elif mode == "nonce":
                quote["check"] = "old"
            elif mode == "expiry":
                quote["until"] += 1
            else:
                quote["sku"] = "different"
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                grade(data)
