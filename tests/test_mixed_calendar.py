"""Independent date combinations, temporal isolation and replay checks."""

import random
import unittest
from collections import Counter
from itertools import combinations, pairwise
from types import SimpleNamespace
from unittest.mock import patch

from optional import mixed_calendar as m
from tools.sale_times import Invalid


def score(days, ranges, history):
    windows = [set(range(l, r + 1)) for l, r in ranges]
    delayed = [{d + 1 for d in w if d < 14} for w in windows]

    def hits(series):
        return sum(bool(w.intersection(days)) for w in series), sum(
            bool(w) and min(w) in days for w in series
        )

    a, b = hits(windows)
    c, d = hits(delayed)
    h = history[m.groups.bits(days)]
    gap = -sum((y - x) ** 2 for x, y in pairwise([0, *days, 15]))
    tie = gap, tuple(-x for x in reversed(days))
    return {
        "spread": (a, b, *tie),
        "opening": (b, *tie),
        "prior": (h, *tie),
        "tie": (a, b, h, *tie),
        "hold": (a, c, b + d, h, *tie),
        "buffer": (a + c, b + d, h, *tie),
        "localHold": (a, c, b + d, *tie),
        "localBuffer": (a + c, b + d, *tie),
    }


class MixedCalendar(unittest.TestCase):
    def test_compare_exhaustive_dates_and_earlier_planner(self):
        rng = random.Random(102)
        history = m.previous(Counter({1: 5, 96: 6, 2048: 8, 8192: 9}))
        solve = m.chooser(history)
        for trial in range(60):
            ranges = [
                tuple(sorted(rng.choices(range(1, 15), k=2))) for _ in range(trial % 6)
            ]
            spans = tuple(m.groups.bits(range(l, r + 1)) for l, r in ranges)
            prior = m.groups.solutions([(l, r + 1) for l, r in ranges])[1]
            for n in m.BUDGETS:
                plans = solve(spans, n)
                self.assertEqual(plans["spread"], prior[n - 1])
                options = {
                    m.groups.bits(days): score(days, ranges, history)
                    for days in combinations(range(1, 15), n)
                }
                for key in next(iter(options.values())):
                    self.assertEqual(
                        max(options, key=lambda q, k=key: options[q][k]), plans[key]
                    )
                self.assertEqual(plans["reserve"] & 8192, 8192)
                self.assertLessEqual(plans["only"].bit_count(), n)

    def test_unseen_windows_never_affect_local_decisions(self):
        flags = (False, True, False)
        known = m.announce([1, 8, 4], flags, 0)
        self.assertEqual(known, m.announce([0, 8, 1 << 13], flags, 0))
        solver = m.chooser(m.previous(Counter({8192: 5, 1: 3})))
        self.assertEqual(solver((), 2)["only"], 0)
        self.assertEqual(solver((), 2)["tie"], 8193)
        self.assertEqual(solver(known, 2)["tie"], 8192 | 8)
        self.assertEqual(solver(known, 2)["only"], 8)
        self.assertEqual(solver(known, 2)["localHold"], 8 | 16)
        self.assertEqual(solver(known, 2)["localBuffer"], 8 | 16)

    def test_outer_boundaries_preserve_eligible_losses(self):
        self.assertEqual(m.announce((1, 3, 8192), (1, 1, 1), (-1, -1, 1)), (1,))
        self.assertEqual(m.announce((4096, 8192), (1, 1), 1), (8192,))
        rows = m.buckets(["one"])
        m.add(rows, [True, False, False], [1, 0, 13], {"one": 4})
        row = rows["one"]
        self.assertEqual((row["first"], row["episode"], row["ever"]), (0, 0, 1))
        self.assertEqual(row["unlistedEver"], 1)
        self.assertEqual(row["silentEpisode"], 0)

    def test_training_occurs_after_decisions(self):
        catalog = {i: (1, i) for i in range(5)}
        days = [{i: 100 for i in range(5)} for _ in range(15)]
        days[1] = dict.fromkeys(catalog, 90)
        history = Counter({8192: 1})
        with patch.object(m.grocery, "load", return_value=(catalog, days)):
            first = m.sample("m1", history)
            second = m.sample("m2", history)
        self.assertEqual(first["priorDates"]["1"], [14])
        self.assertEqual(second["priorDates"]["1"], [1])
        self.assertEqual(first["methods"]["exact"]["1"]["prior"]["episode"], 0)
        self.assertEqual(second["methods"]["exact"]["1"]["prior"]["episode"], 5)

    def test_public_release_clock_and_skips(self):
        elapsed = [1, 7, 13]
        plans = m.short_plans(elapsed, None, 2, 2)
        self.assertEqual((plans["only"], plans["opening"], plans["common"]), (0, 5, 6))
        late = m.short_plans(elapsed, 15, 13, 2)
        self.assertEqual((late["only"], late["opening"], late["common"]), (0, 4, 4))
        early = m.short_plans(elapsed, 1, 1, 2)
        self.assertEqual((early["opening"], early["reserve"]), (3, 5))

    def test_duplicate_prices_registration_and_future_excluded(self):
        page = SimpleNamespace(
            day=5,
            products={
                (1, 1, 1): {2: 10},
                (1, 2, 2): {3: 10, 4: 20},
                (1, 3, 5): {5: 10},
                (1, 4, 6): {7: 10},
                (2, 2, 2): {8: 10, 9: 10},
            },
        )
        self.assertEqual(m.newly_observed(1, page), {(1, 3), (2, 2)})

    def test_stored_rows_and_policy_bound(self):
        self.assertEqual(m.early.notice.digest(m.OUT), m.PIN)
        data = m.validate(m.read(m.OUT))
        self.assertEqual(m.encoded(data), m.OUT.read_bytes())
        self.assertEqual(data["tested"]["population"]["eligible"], 86624)
        row = data["months"]["2026-11"]["methods"]["mix"]["2"]["localHold"]
        row["reads"] += 1
        with self.assertRaises(Invalid):
            m.validate(data)
