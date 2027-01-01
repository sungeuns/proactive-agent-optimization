"""Independent enumeration and accounting for the one-cent drop replay."""

import itertools
import unittest

from optional import rebound_cent as r


class ReboundCent(unittest.TestCase):
    def test_union_of_first_two_for_every_admissible_cap(self):
        for prices in itertools.product((18, 19, 20, 21), repeat=5):
            for high in (19, 20, 21, 22):
                schedules = r.schedule(prices, high)
                for mode, maximum in (
                    ("plain", 21),
                    ("drop", high - 1),
                    ("unsafe", 95 * high // 100),
                ):
                    expected = set()
                    for cap in range(18, maximum + 1):
                        eligible = [t for t, x in enumerate(prices) if x <= cap]
                        expected.update(eligible[:2])
                    self.assertEqual(schedules[mode], expected)
                self.assertEqual(schedules["all"], set(range(5)))

    def test_last_day_total_recomputed_and_conflicting_view(self):
        daily = [{} for _ in range(10)]
        daily[0][1] = 2000
        daily[1][1] = 1999
        daily[9][1] = 2200
        self.assertEqual(r.public_highs(daily), {1: 2249})
        self.assertEqual(dict(r.budgets(3, daily, 1)), {"old": 2136})
        daily[9].clear()
        self.assertEqual(dict(r.budgets(3, daily, 1)), {"new": 2248, "old": 2136})
        self.assertFalse(r.budgets(2, daily, 1))
        self.assertFalse(r.budgets(1027, daily, 1))
        r.source.merge(daily[1], 1, 1998)
        self.assertFalse(r.budgets(3, daily, 1))
        self.assertEqual(r.public_highs(daily), {1: 2000})

    def test_unsafe_threshold_late_recovery(self):
        scores = r.score([99, 99, 95], 100, {99: 2, 94: 1})
        self.assertEqual(scores["drop"]["first"], 2)
        self.assertEqual(scores["drop"]["second"], 2)
        self.assertEqual(
            scores["unsafe"],
            {
                "posts": 1,
                "attempts": 3,
                "first": 0,
                "second": 0,
                "ever": 2,
                "after_loss": 2,
            },
        )
        self.assertEqual(r.score([99, 99], 100, {99: 1})["unsafe"]["ever"], 0)

    def test_late_enrollment_and_wrong_public_reference(self):
        self.assertNotIn(2, r.schedule([90, 90, 90], 100)["drop"])
        self.assertIn(0, r.schedule([90], 100)["drop"])
        self.assertEqual(r.score([103], 100, {104: 1})["drop"]["first"], 0)
        self.assertEqual(r.score([103], 105, {104: 1})["drop"]["first"], 1)

    def test_monthly_totals(self):
        totals = r.totals(r.load())
        self.assertEqual(
            [totals[x] for x in ("old_pairs", "old_hits", "pairs", "products", "prep")],
            [8697, 1300, 8690, 6740, 48],
        )
        expected = {
            "all": (232582, 351084, 2103, 2028, 2103, 2028, 383607, 383382),
            "plain": (28179, 36725, 2103, 2028, 2103, 2028, 69248, 69023),
            "drop": (3494, 4497, 2103, 2028, 2103, 2028, 37020, 36795),
            "unsafe": (2220, 2876, 1298, 1250, 1300, 1251, 32990, 32843),
        }
        keys = (
            "posts",
            "attempts",
            "first",
            "second",
            "ever",
            "after_loss",
            "requests",
            "requests_after_loss",
        )
        for mode, counts in expected.items():
            self.assertEqual(tuple(totals[mode][k] for k in keys), counts)
