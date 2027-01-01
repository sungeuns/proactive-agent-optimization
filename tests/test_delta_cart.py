"""Reconcile stored checkout observations, lists, and receipt decisions offline."""

import hashlib
import json
import unittest

from optional.woo.delta_cart import REPORT
from tools.pack_woo import price_package
from tools.woo_list import unpack


class DeltaCart(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(REPORT.read_bytes())
        cls.trials = cls.data["trials"]

    def test_only_target_moves_and_shipping_leaves_public_rows_identical(self):
        self.assertEqual(
            self.data["plugin_sha256"], hashlib.sha256(price_package()).hexdigest()
        )
        self.assertEqual(self.data["orders"], 0)
        self.assertEqual(
            [t["name"] for t in self.trials], ["shipping", "below_minimum"]
        )
        initial = self.trials[0]["phases"][0]["snapshot"]["items"]
        self.assertEqual(len(initial), 100)
        key = initial[-1][0]
        last = 0
        for trial, price in zip(self.trials, (100000, 99999), strict=True):
            phases = trial["phases"]
            self.assertEqual(
                [p["phase"] for p in phases],
                ["baseline", "drop", "terms", "repeat", "end"],
            )
            self.assertEqual(
                [p["before_coupon"] for p in phases], [False, False, True, True, True]
            )
            for p, amount in zip(
                phases, (150000, price, price, price, 150000), strict=True
            ):
                doc = p["snapshot"]
                self.assertEqual(len(unpack(doc)), 100)
                self.assertEqual(doc["market"], "lab-kr")
                self.assertGreater(doc["observed"], last)
                self.assertEqual(doc["until"] - doc["observed"], 30)
                last = doc["observed"]
                self.assertEqual(doc["items"], [*initial[:-1], [key, "UTC", amount, 1]])

    def test_independent_guest_checks_and_total_crossings(self):
        expectations = [
            [140000, 105000, 90000, 90000, 140000],
            [140000, 104999, 104999, 104999, 140000],
        ]
        for trial, totals in zip(self.trials, expectations, strict=True):
            for phase, total in zip(trial["phases"], totals, strict=True):
                snapshot = phase["snapshot"]
                item_price = snapshot["items"][-1][2]
                readers = phase["lanes"]
                last = snapshot["observed"] * 1000
                for quote in (
                    phase["oracle"],
                    readers["fresh"]["cart"],
                    readers["changes_only"]["cart"],
                ):
                    if quote is None:
                        continue
                    self.assertTrue(
                        last
                        <= quote["from_ms"]
                        <= quote["to_ms"]
                        < snapshot["until"] * 1000
                    )
                    last = quote["to_ms"]
                    self.assertEqual(quote["total"], total)
                    self.assertEqual((quote["tax"], quote["discount"]), (0, 10000))
                    self.assertEqual(quote["shipping"], total + 10000 - item_price)

    def test_missed_crossing_and_no_duplicate_receipt_after_restart(self):
        for trial in self.trials:
            positive = trial["name"] == "shipping"
            for lane in ("fresh", "changes_only"):
                rows = [p["lanes"][lane] for p in trial["phases"]]
                expected = ["enroll", "ineligible", "skip", "skip", "skip"]
                if lane == "fresh":
                    expected[2:4] = (
                        ["recorded", "skip"]
                        if positive
                        else ["ineligible", "ineligible"]
                    )
                self.assertEqual([r["decision"] for r in rows], expected)
                self.assertEqual(
                    [bool(r["cart"]) for r in rows], [d != "skip" for d in expected]
                )
                self.assertEqual(
                    trial["post_enrollment_carts"][lane],
                    sum(d != "skip" for d in expected[1:]),
                )
                inbox = []
                for row in rows:
                    if row["decision"] == "recorded":
                        (receipt,) = row["inbox"]
                        self.assertEqual(
                            (receipt["total"], receipt["sku"], receipt["version"]),
                            (90000, "UTC", 3),
                        )
                        self.assertTrue(
                            row["cart"]["to_ms"] // 1000
                            <= receipt["received"]
                            < row["cart"]["from_ms"] // 1000 + 3
                        )
                        inbox = [receipt]
                    self.assertEqual(row["state"], "complete" if inbox else "active")
                    self.assertEqual(row["inbox"], inbox)
