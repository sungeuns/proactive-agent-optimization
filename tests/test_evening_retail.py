"""Offline checks of schedule fitting, held-out time windows and saved totals."""

import json
import unittest
from collections import Counter
from datetime import date
from unittest.mock import patch

from optional import evening_retail as e


class RetailTiming(unittest.TestCase):
    def test_every_purchase_minute_against_literal_rule(self):
        self.assertEqual((len(e.SLOTS), len(e.EVENING)), (105, 7))
        for window in (e.DEFAULT, (120, 480), (120, e.WEEK)):
            for t in range(e.WEEK):
                allowed = [
                    i for i, x in enumerate(e.SLOTS) if window[0] <= t - x < window[1]
                ]
                self.assertEqual(list(e.slots(e.eligible(t, window))), allowed)
        self.assertFalse(e.eligible(119) & 1)
        self.assertTrue(e.eligible(120) & 1)
        self.assertTrue(e.eligible(1559) & 1)
        self.assertFalse(e.eligible(1560) & 1)

    def test_any_and_coupon_do_not_rescue_first(self):
        rows = [(3600, True), (45, False), (3600, True)]
        self.assertEqual(e.target(rows), 0)
        self.assertEqual(e.target(rows, "any"), e.eligible(3600))
        self.assertEqual(e.target(rows, "coupon"), e.eligible(3600))
        self.assertIsNone(e.target([(400, False)], "coupon"))
        self.assertIsNone(e.target([]))

    def test_cutoffs_no_future_or_selection_leak(self):
        start = e.GROCERY.toordinal() * e.DAY + 18 * 60
        end = start + (e.TRAIN + e.TEST) * e.WEEK
        rows = [("old", start - 1, False), ("during", start, False), ("end", end, True)]
        fitted = e.train(e.weeks(rows, e.GROCERY))
        self.assertEqual(set(fitted), {"during"})
        rows += [("during", end - 1, False), ("new", start + e.TRAIN * e.WEEK, True)]
        logs = e.weeks(rows, e.GROCERY)
        self.assertEqual(e.train(logs), fitted)
        score = e.score(logs, fitted)
        self.assertEqual((score["checks"], score["observed"]), (26, 1))
        self.assertEqual(score["hits"]["expiry"], 1)
        self.assertEqual(score["hits"]["release"], 0)

    def test_rotate_control_preserves_profile_within_group(self):
        logs = {
            h: {week: [(240 + index * e.DAY, False)] for week in range(n)}
            for index, (h, n) in enumerate([("a", 3), ("b", 2), ("c", 12), ("d", 7)])
        }
        chosen = e.train(logs)
        for freq in ["01_04", "05_12"]:
            assignments = [v for g, v in chosen.values() if g == freq]
            self.assertEqual(len(assignments), 2)
            self.assertEqual(
                Counter(v["control"] for v in assignments),
                Counter(v["own"] for v in assignments),
            )
            self.assertTrue(all(v["own"] != v["control"] for v in assignments))

    def test_coupon_refit_does_not_drop_unseen_or_inactive(self):
        logs = {"a": {0: [(600, False)]}, "b": {1: [(240, True)], 24: [(240, True)]}}
        choices = e.train(logs, "coupon")
        p = e.score(logs, choices, "coupon")
        self.assertEqual((p["users"], p["checks"], p["observed"]), (2, 52, 1))
        self.assertEqual(p["hits"]["own"], 1)

    def test_invoice_duplicates_and_identity_or_minute_conflicts(self):
        row = {
            "A": "1",
            "B": "12345",
            "D": "1",
            "E": "40000",
            "F": "1",
            "G": "a",
            "H": "United Kingdom",
        }
        other = dict(row, A="2")
        data = [
            row,
            row,
            other,
            dict(other, E="40001"),
            dict(row, A="3"),
            dict(row, A="3", G="b"),
        ]
        with patch.object(e, "uk_rows", return_value=data):
            rows, counts = e.uk()
        self.assertEqual(len(rows), 1)
        self.assertEqual(counts["inconsistent_invoices"], 2)

    def test_invoice_conflict_cannot_exclude_train_from_test(self):
        boundary = e.UK.toordinal() - date(1899, 12, 30).toordinal() + 7 * e.TRAIN
        row = {
            "A": "1",
            "B": "12345",
            "D": "1",
            "E": str(boundary),
            "F": "1",
            "G": "a",
            "H": "United Kingdom",
        }
        conflict = dict(row, E=str(boundary + 1))
        with (
            patch.object(e, "uk_rows", return_value=[row, conflict]),
            self.assertRaises(ValueError),
        ):
            e.uk()

    def test_basket_coupon_or_and_consistency(self):
        normal = ("h", "b", 1, 1, 0, 1500000000)
        discount = ("h", "b", 1, 1, 1, 1500000001)
        with patch.object(e, "grocery_rows", return_value=[normal, discount, normal]):
            rows, _ = e.grocery()
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0][-1])
        with (
            patch.object(
                e,
                "grocery_rows",
                return_value=[normal, ("h", "b", 1, 1, 1, 1500000060)],
            ),
            self.assertRaises(ValueError),
        ):
            e.grocery()

    def test_offline_saved_results_and_mutation(self):
        report = json.loads(e.OUT.read_text())
        e.validate(report)
        grocery = report["grocery"]
        self.assertEqual(grocery["all"]["checks"], 62010)
        self.assertEqual(grocery["all"]["hits"]["own"], 8087)
        self.assertEqual(grocery["refit"]["coupon"]["observed"], 3851)
        self.assertEqual(report["uk"]["all"]["observed"], 5234)
        grocery["all"]["paired"]["own-peers"]["loss"] += 1
        with self.assertRaises(ValueError):
            e.validate(report)


if __name__ == "__main__":
    unittest.main()
