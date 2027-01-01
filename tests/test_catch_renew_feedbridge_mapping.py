"""Recalculate the paired FeedBridge trial from frozen seller and guest evidence."""

import json
import subprocess
import sys
import unittest
from copy import deepcopy
from datetime import datetime

from optional import catch_renew_feedbridge_mapping as mapping

EXPECTED = [
    289000,
    269800,
    283240,
    289000,
    269800,
    289000,
    289000,
    289000,
    269800,
    289000,
]
START = 1956618137
END = 1956625499


class FeedBridge(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = mapping.frozen()
        cls.trials = cls.data["trials"]

    def test_actual_prices_and_cart_sequences(self):
        self.assertEqual([t["reverse"] for t in self.trials], [False, True])
        for trial in self.trials:
            rows = trial["rows"]
            self.assertEqual(len(rows), 13)
            for row, gross in zip(rows, EXPECTED + [289000] * 3, strict=True):
                first = gross - 97000
                cart = row["guest"]["cart"]
                self.assertEqual(
                    cart["lines"], [[2, first // 2, first], [1, 97000, 97000]]
                )
                self.assertEqual(
                    cart["steps"], [97000 if trial["reverse"] else first, gross]
                )
                self.assertEqual(cart["total"], gross)
                self.assertTrue(row["sameAfterCart"])

    def test_exact_inputs_cannot_distinguish_different_answers(self):
        for trial in self.trials:
            rows = trial["rows"][:10]
            for row in rows:
                self.assertEqual(row["coupons"], [])
                self.assertEqual(row["products"], rows[0]["products"])
                for sku, unit in [("OW-Q", 96000), ("OW-S", 97000)]:
                    attrs = row["products"][sku]["input"]["productAttributes"]
                    self.assertEqual(
                        attrs["price"],
                        {"currencyCode": "KRW", "amountMicros": str(unit * 1000000)},
                    )
                    self.assertNotIn("salePrice", attrs)
                    self.assertNotIn("salePriceEffectiveDate", attrs)
            self.assertEqual(len({r["guest"]["cart"]["total"] for r in rows}), 3)
            score = mapping.summarize(rows)
            self.assertEqual(score["pairsWithSameInputs"], 45)
            self.assertEqual(score["differentTotals"], 6 * 3 + 6 * 1 + 3 * 1)
            self.assertEqual(score["differentEligibility"], 7 * 3)
            self.assertEqual(score["maxExactWithoutContext"], 6)
            self.assertEqual(score["maxEligibilityWithoutContext"], 7)

    def test_quantity_match_and_table_trigger(self):
        for trial in self.trials:
            rows = trial["rows"][:10]
            two, three = rows[1]["guest"], rows[3]["guest"]
            self.assertEqual(two["surface"].replace(" 2 ", " 3 "), three["surface"])
            self.assertEqual(mapping.table_total(two), 269800)
            self.assertEqual(mapping.table_total(three), 289000)
            score = mapping.summarize(rows)
            self.assertEqual(score["quantityTable"]["exactEntries"], 3)
            self.assertEqual(score["unitArithmetic"]["exactEntries"], 0)
            self.assertEqual(score["ignoringQuantity"]["exactEntries"], 2)
            self.assertEqual(score["ignoringQuantity"]["extraEntries"], 1)
            self.assertEqual(
                score["onTableChange"]["cartReads"],
                [
                    "off",
                    "ten",
                    "three",
                    "otherQty",
                    "restore",
                    "remove",
                    "during",
                    "after",
                ],
            )
            self.assertEqual(score["onTableChange"]["equal"], 10)

    def test_observed_window_uses_same_stored_rule(self):
        for trial in self.trials:
            a, b, c = trial["rows"][7:10]
            self.assertEqual(a["rule"], b["rule"])
            self.assertEqual(a["rule"], c["rule"])
            enabled, start, stop = a["rule"]
            self.assertEqual(enabled, 1)
            self.assertEqual(stop - start + 1, 5)
            lo = (start - 32400) * 1000
            hi = (stop + 1 - 32400) * 1000
            self.assertLess(a["after"], lo)
            self.assertTrue(lo <= b["before"] < b["after"] < hi)
            self.assertGreaterEqual(c["before"], hi)
            self.assertEqual(
                [bool(r["guest"]["surface"]) for r in (a, b, c)], [False, True, False]
            )

    def test_future_dates_and_coupon_positive_controls(self):
        for trial in self.trials:
            rows = trial["rows"]
            self.assertEqual(rows[6]["rule"], [1, START + 32400, END + 32400])
            native = rows[10]["products"]["OW-Q"]
            self.assertEqual(native["native"]["from"], START)
            self.assertEqual(native["native"]["to"], END)
            sale = native["input"]["productAttributes"]
            self.assertEqual(sale["salePrice"]["amountMicros"], "86400000000")
            dates = sale["salePriceEffectiveDate"]
            self.assertEqual(
                [
                    datetime.fromisoformat(dates[k]).timestamp()
                    for k in ("startTime", "endTime")
                ],
                [START, END],
            )
            self.assertEqual(rows[11]["products"], rows[0]["products"])
            self.assertEqual([len(r["coupons"]) for r in rows], [0] * 12 + [1])
            [coupon] = rows[12]["coupons"]
            mapped = coupon["attributes"]
            self.assertEqual(mapped["couponValueType"], "PERCENT_OFF")
            self.assertEqual(mapped["percentOff"], "10")
            self.assertEqual(mapped["itemIdInclusion"], [native["input"]["offerId"]])

    def test_mismatch_is_detected(self):
        for loc, path, bad in [
            (
                1,
                ["products", "OW-Q", "input", "productAttributes", "title"],
                "another offer",
            ),
            (2, ["coupons"], [{}]),
            (3, ["guest", "surface"], ""),
            (5, ["guest", "cart", "steps", 1], 269800),
            (8, ["after"], self.trials[0]["start"] * 1000 + 5000),
            (10, ["products", "OW-Q", "native", "to"], END - 1),
            (12, ["coupons", 0, "attributes", "percentOff"], "12"),
        ]:
            with self.subTest(loc=loc, path=path):
                obj = deepcopy(self.data)
                row = obj["trials"][0]["rows"][loc]
                for key in path[:-1]:
                    row = row[key]
                row[path[-1]] = bad
                with self.assertRaises(ValueError):
                    mapping.replay(obj)

    def test_offline_cli(self):
        raw = subprocess.check_output(
            [sys.executable, "-B", "-S", "-m", mapping.__name__], cwd=mapping.ROOT
        )
        self.assertEqual(json.loads(raw), mapping.replay(self.data))
