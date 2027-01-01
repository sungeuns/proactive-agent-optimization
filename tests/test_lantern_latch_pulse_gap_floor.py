"""Exhaustively compare exact minima against all tiny integer read schedules."""

import unittest
from collections import Counter
from copy import deepcopy
from itertools import chain, combinations_with_replacement, pairwise

from optional import lantern_latch_pulse_gap_floor as floor

W = floor.WEEK


def instances(close, size):
    candidates = [(a, b) for a in range(1, close + 1) for b in range(a, close + 1)]
    return chain.from_iterable(
        combinations_with_replacement(candidates, k) for k in range(size + 1)
    )


def brute(groups, close):
    """Every group always closes. All discretionary visit subsets are allowed."""
    m = (close - 1) * len(groups)
    best = [0] * (m + 1)
    for mask in range(1 << m):
        covered = 0
        for index, windows in enumerate(groups):
            ticks = [close]
            for i in range(close - 1):
                if mask & (1 << ((close - 1) * index + i)):
                    ticks.append(i + 1)
            covered += sum(any(a <= t <= b for t in ticks) for a, b in windows)
        best[mask.bit_count()] = max(best[mask.bit_count()], covered)
    return best


class Minimum(unittest.TestCase):
    def test_every_multiset_of_at_most_four_windows_on_five_ticks(self):
        for windows in instances(5, 4):
            expected = brute((windows,), 5)
            optimal = floor.curve(windows, 5)
            self.assertEqual(
                tuple(expected[: expected.index(len(windows)) + 1]), optimal
            )
            gains = [b - a for a, b in pairwise(optimal)]
            self.assertEqual(gains, sorted(gains, reverse=True))

    def test_complete_two_store_optima_for_all_targets_and_budgets(self):
        for groups in combinations_with_replacement(instances(3, 2), 2):
            expected = brute(groups, 3)
            gains = Counter()
            close_hits = 0
            for windows in groups:
                values = floor.curve(windows, 3)
                close_hits += values[0]
                gains.update(str(b - a) for a, b in pairwise(values))
            for target in range(expected[-1] + 1):
                need = next(i for i, v in enumerate(expected) if v >= target)
                for budget, hits in enumerate(expected):
                    self.assertEqual(
                        floor.pooled(close_hits, gains, target, budget), (need, hits)
                    )

    def test_exclude_nonhourly_and_respect_duration_and_week_boundaries(self):
        spans = [
            (1, 1800),
            (1, 1801),
            (1800, 1801),
            (1801, 5000),
            (W - 10800, W + 1),
            (W - 10801, W + 1),
            (W - 1, W),
            (W, W + 1),
        ]
        self.assertEqual(
            list(floor.windows(spans)),
            [(1, 1800), (1800, 1800), (W - 10800, W), (W - 10801, W - 1), (W, W)],
        )
        self.assertEqual(floor.curve(floor.windows(spans)), (2, 4, 5))

    def test_close_mandatory_even_with_empty_weeks_and_no_claim(self):
        row = floor.blank()
        for _ in range(10):
            floor.score(row, [])
        m = floor.summarize(row)
        self.assertEqual((m["minimum95"], m["minimum100"]), (10, 10))
        self.assertFalse(m["can95_10x"])
        self.assertFalse(m["can100_100x"])

    def test_round_after_pooling_and_per_week_cap(self):
        row = floor.blank()
        floor.score(row, [(1800 + i * 3600, 1801 + i * 3600) for i in range(19)])
        floor.score(row, [(W, W + 1)])
        m = floor.summarize(row)
        self.assertEqual((m["target95"], m["minimum95"], m["minimum100"]), (19, 20, 21))
        self.assertEqual(m["hits_100x"], 2)
        self.assertEqual(row["counts"]["hits_cap14"], 15)
        self.assertEqual(row["counts"]["over14_weeks"], 1)
        self.assertTrue(m["can100_10x"])

    def test_forbid_reversed_ranges_and_impossible_targets(self):
        for start, end in ((0, 1), (1, W + 1), (2, 1), (True, 1), (1, 1.0)):
            with self.assertRaises(ValueError):
                floor.curve([(start, end)])
        with self.assertRaises(ValueError):
            floor.pooled(1, {"2": 1}, 4, 2)
        with self.assertRaises(ValueError):
            floor.pooled(1, {}, 1, -1)


class Panel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = floor.read()

    def test_annual_paired_denominators_and_reaggregation(self):
        density = floor.density.read()
        for year in floor.YEARS:
            for size in (100, 500):
                for tag in ("one", "tenth", "all"):
                    r = floor.totals(self.doc, size, tag, (year,))
                    prior = floor.density.totals(density, size, tag, (year,))
                    self.assertEqual(
                        r["hourly_within3h"], prior["arms"]["hourly"]["within3h"]
                    )
                    self.assertEqual(
                        r["hourly_requests"], prior["arms"]["hourly"]["requests"]
                    )
                    self.assertEqual(r["episodes"], prior["episodes"])
                    self.assertEqual(r["watched"], prior["watched"])
                    self.assertLessEqual(r["target95"], r["hourly_within3h"])
                    self.assertGreaterEqual(
                        r["target95"] * 100, r["hourly_within3h"] * 95
                    )
                    self.assertLess(
                        (r["target95"] - 1) * 100, r["hourly_within3h"] * 95
                    )
                    if not r["hourly_within3h"]:
                        self.assertFalse(r["can100_10x"])
                        self.assertFalse(r["can95_100x"])

    def test_full_catalog_limits_and_scarce_watches(self):
        for years, n, hourly, need, complete, max14 in (
            (floor.MAIN, 100, 22398, 12257, 13376, 21736),
            (floor.EXTRA, 100, 2684, 1883, 2017, 2624),
            (floor.MAIN, 500, 22398, 4747, 5866, 20238),
            (floor.EXTRA, 500, 2684, 792, 926, 2448),
        ):
            all_items = floor.totals(self.doc, n, "all", years)
            self.assertEqual(
                (
                    all_items["hourly_within3h"],
                    all_items["minimum95"],
                    all_items["minimum100"],
                    all_items["hits_cap14"],
                ),
                (hourly, need, complete, max14),
            )
            self.assertEqual(max14 >= all_items["target95"], n == 100)
            for tag in floor.WATCH:
                r = floor.totals(self.doc, n, tag, years)
                self.assertTrue(r["can100_10x"])
                self.assertEqual(r["hits_10x"], r["hourly_within3h"])
                self.assertEqual(
                    r["can95_100x"], tag == "one" or (n == 100 and tag == "tenth")
                )
                annual = [floor.totals(self.doc, n, tag, (year,)) for year in years]
                self.assertEqual(sum(t["minimum100"] for t in annual), r["minimum100"])
                self.assertLessEqual(
                    r["minimum95"], sum(t["minimum95"] for t in annual)
                )

    def test_reject_wrong_reference_counts_metrics_and_marginal_gains(self):
        for section, key in (
            ("counts", "weeks"),
            ("counts", "hourly_within3h"),
            ("metrics", "minimum95"),
            ("metrics", "hits_100x"),
            ("gains", "1"),
        ):
            doc = deepcopy(self.doc)
            part = doc["panels"]["2019"]["500"]["all"][section]
            part[key] += 1
            with self.subTest(section=section, key=key), self.assertRaises(ValueError):
                floor.check(doc)
