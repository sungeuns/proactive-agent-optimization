"""Validate the synthetic WooCommerce cart and reader evidence without PHP or Chromium."""

import json
import unittest
from itertools import product

from optional.woo.compare import REPORT, agrees, grade, summarize


class WooCarts(unittest.TestCase):
    def setUp(self):
        self.report = json.loads(REPORT.read_bytes())
        self.rows = self.report["paired"]

    def test_full_factorial_and_cart_prices(self):
        prices = (
            85000,
            89999,
            90000,
            99999,
            100000,
            100001,
            109999,
            110000,
            110001,
            120000,
        )
        self.assertEqual(self.report["orders"], 0)
        self.assertEqual(self.report["cart_matches"], 40)
        self.assertEqual(self.report["control_matches"], 15)
        self.assertEqual(self.report["rejected_bad_inputs"], 5)
        self.assertEqual(len(self.rows), 80)
        cells = set()
        for row in self.rows:
            sku = row["sku"]
            terms = row["terms"]
            before = terms["before_coupon"]
            coupon = row["coupon"]
            price = prices[int(sku[1:])]
            cells.add((sku, coupon, before, row["style"]))
            self.assertEqual((terms["minimum"], terms["fee"]), (100000, 15000))
            fee = 0 if price >= (100000 if before else 100000 + coupon) else 15000
            cost = price + fee - coupon
            self.assertEqual(row["shipping"], fee)
            self.assertEqual(row["item"], price)
            self.assertEqual(row["total"], cost)
            self.assertEqual(row["guest_api_total"], cost)
            guesses = row["guess"]
            self.assertEqual(guesses["schema"], price)
            self.assertEqual(guesses["item"], price)
            self.assertEqual(guesses["net"], price - coupon)
            self.assertEqual(guesses["narrow_a"], None if row["style"] else cost)
            for key in ("broad_a", "broad_b", "narrow_b"):
                self.assertEqual(guesses[key], cost)
        self.assertEqual(
            cells,
            set(
                product((f"P{i}" for i in range(10)), (0, 10000), (False, True), (0, 1))
            ),
        )

    def test_grading_and_paired_counts(self):
        self.assertEqual(grade(100000, 100000), "hit")
        self.assertEqual(grade(100000, 99999), "wrong")
        self.assertEqual(grade(100001, 100000), "wrong")
        self.assertEqual(grade(100001, 100001), "quiet")
        self.assertEqual(grade(100000, None), "miss")
        summary = self.report["all"]
        self.assertEqual(summarize(self.rows), summary)
        self.assertEqual(summary["eligible"], 30)
        for i in (0, 1):
            subset = [r for r in self.rows if r["style"] == i]
            self.assertEqual(summarize(subset), self.report["styles"][i])
        for key, hits, wrong, miss, above in [
            ("item", 4, 36, 8, 18),
            ("schema", 4, 36, 8, 18),
            ("net", 14, 38, 0, 22),
            ("narrow_a", 15, 0, 15, 0),
            ("narrow_b", 30, 0, 0, 0),
            ("broad_a", 30, 0, 0, 0),
            ("broad_b", 30, 0, 0, 0),
        ]:
            r = summary[key]
            self.assertEqual(
                (r["hit"], r["wrong"], r["miss"], r["wrong_above_limit"]),
                (hits, wrong, miss, above),
            )
            self.assertEqual(hits + wrong + miss + r["quiet"], 80)
            self.assertEqual(hits + wrong - above + miss, 30)
        self.assertEqual(
            summary["narrow_eligible"],
            {"both": 15, "a_only": 0, "b_only": 15, "neither": 0},
        )
        self.assertEqual(summary["broad_eligible"]["both"], 30)

    def test_failure_controls_and_public_offer(self):
        a, b = [self.report["controls"][k] for k in ("cart", "rest")]
        self.assertEqual(set(a) - set(b), {"wrong_variation", "missing_rate"})
        self.assertEqual(len(b), 15)
        for k, v in b.items():
            self.assertTrue(agrees(a[k], v))
        self.assertFalse(agrees(a["one_won"], b["tax"]))
        self.assertFalse(agrees(a["unknown_coupon"], b["sold_out"]))
        for name, status in [
            ("expired_coupon", "coupon_rejected"),
            ("unknown_coupon", "coupon_rejected"),
            ("restricted_coupon", "coupon_rejected"),
            ("sold_variation", "unavailable"),
            ("sold_out", "unavailable"),
            ("absent_zone", "no_shipping"),
            ("wrong_variation", "invalid_variation"),
            ("missing_variation", "invalid_variation"),
            ("missing_rate", "no_shipping"),
        ]:
            self.assertEqual(a[name]["status"], status)
            self.assertIsNone(a[name]["total"])
        for k, total in [
            ("one_won", 114999),
            ("tax", 110000),
            ("virtual", 70000),
            ("unannounced", 150000),
            ("queen", 120000),
            ("before_change", 100000),
            ("fee_change", 100001),
        ]:
            self.assertEqual(a[k]["total"], total)
        self.assertEqual(a["one_won"]["discount"], 1)
        self.assertEqual(a["tax"]["tax"], 10000)
        self.assertEqual(a["stock_change"]["status"], "unavailable")
        pages = self.report["public"]
        self.assertEqual(len(pages), 19)
        self.assertEqual(pages["BED"]["low"], 80000)
        self.assertEqual(pages["BED-QUEEN"]["price"], 120000)
        self.assertEqual(pages["LATER"]["price"], 150000)
        self.assertFalse(pages["LATER"]["both_times"])
        for i in range(10):
            p = pages[f"P{i}"]
            self.assertTrue(p["both_times"])
            self.assertFalse(p["shipping_rate"])
