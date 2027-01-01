"""Out-of-year seller policies. No real subscriptions, downloads or sales."""

import copy
import unittest
from collections import Counter
from fractions import Fraction

from optional import catch_renew_crossing_cost_shift as shift


class Shift(unittest.TestCase):
    def test_rank_width_then_last_interest_then_number(self):
        widths = {
            1: Fraction(1, 10),
            5: Fraction(2, 5),
            6: Fraction(1, 10),
            2: Fraction(1, 10),
        }
        picked, full = shift.choose(widths, {6, 2}, [], 20, Counter())
        self.assertFalse(full)
        self.assertEqual(picked, {"limited": [2, 6], "width": [5, 2], "ratio": [5, 2]})
        picked, full = shift.choose(
            widths,
            {6, 2},
            [(100, 100), (100, 100), (100, 100), (100, 75)],
            20,
            Counter(),
        )
        self.assertFalse(full)
        picked, full = shift.choose(
            widths, {6, 2}, [(100, 0), (100, 100), (100, 100), (100, 76)], 20, Counter()
        )
        self.assertTrue(full)
        self.assertEqual(picked["ratio"], [5, 2, 6, 1])

    def test_no_lookahead_and_ten_percent(self):
        def interval(demand):
            return {i: (Fraction(1, 3), [demand]) for i in range(40)}

        records = list(
            shift.evaluate([interval(3), interval(0), interval(0), interval(4)], 0)
        )
        self.assertEqual(records[0]["width_pre"], 0)
        self.assertEqual(records[1]["width_pre"], 4)
        self.assertEqual(records[1]["ratio_pre"], 40)
        self.assertEqual(records[1]["ratio_breach"], 1)
        self.assertEqual(records[2]["width_pre"], 0)
        self.assertEqual(records[2]["ratio_pre"], 0)
        self.assertEqual(records[3]["width_pre"], 0)
        self.assertEqual(sum(x["width_waste"] for x in records), 4)
        self.assertEqual(sum(x["ratio_waste"] for x in records), 40)

    def test_same_bucket_except_missing_users(self):
        prices = [101] * shift.base.DAYS
        for i in range(shift.base.WINDOWS):
            prices[7 * i + 3] = 134
        n, series = shift.segments(31, {6: prices})
        self.assertEqual(n, 13)
        for j, s in enumerate(series):
            width, demand = s[6]
            self.assertEqual(width, Fraction(33, 101))
            self.assertGreater(demand[3], 0)
            self.assertEqual(demand[6], 0 if 7 <= j < 10 else demand[3])

    def test_archive_and_cost_limits(self):
        d = shift.verified()
        for t in d["totals"].values():
            for key in ("width", "limited"):
                self.assertLessEqual(10 * t[key + "_waste"], t["keys"])
                self.assertNotIn(key + "_breach", t)
        bad = copy.deepcopy(d)
        bad["weeks"]["pause"][8]["agents"] += 1
        with self.assertRaises(ValueError):
            shift.validate(bad)
