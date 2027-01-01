"""Independent small-grid checks of coverage and the break-even calculations."""

import itertools
import json
import unittest
from fractions import Fraction

from optional.wake_bounds import (
    REPORT,
    hits,
    live,
    optimum,
    plan,
    report,
    scenario,
)


class WakeBoundsTests(unittest.TestCase):
    def test_replay(self):
        self.assertEqual(report(), json.loads(REPORT.read_text()))

    def test_live_budget(self):
        grid = live(0)
        self.assertEqual(grid["maxHitsByBudget"], [0, 3, 6, 9])
        self.assertEqual(grid["blind"]["optimal"]["ticks"], [4, 7, 10])
        self.assertEqual(len(grid["blind"]["five"]["startsHit"]), 6)
        self.assertEqual(live(1)["maxHitsByBudget"], [0, 2, 4, 6, 8, 9])
        self.assertEqual(live(2)["maxHitsByBudget"], list(range(10)))
        self.assertEqual(hits([2, 3, 4, 5, 6], [5], 3), [3, 4, 5])

    def test_minimum_worst_and_total_independent_enumeration(self):
        for n in range(1, 8):
            starts = range(1, n + 1)
            for width in range(1, 5):
                candidates = []
                for size in range(1, n + 1):
                    for ticks in itertools.combinations(starts, size):
                        costs = [
                            next(
                                (
                                    i
                                    for i, t in enumerate(ticks, 1)
                                    if s <= t + 0.15 < s + width
                                ),
                                0,
                            )
                            for s in starts
                        ]
                        if min(costs):
                            candidates.append((max(costs), sum(costs)))
                expected = tuple(map(min, zip(*candidates)))
                self.assertEqual(optimum(n, width), expected)
                self.assertEqual(hits(starts, plan(1, n, width), width), list(starts))

    def test_clipped_bounds_and_silent_edit(self):
        for width, error in itertools.product(range(1, 4), range(7)):
            costs = []
            for predicted in range(2, 11):
                lo, hi = max(predicted - error, 2), min(predicted + error, 10)
                ticks = plan(lo, hi, width)
                self.assertEqual(
                    hits(range(lo, hi + 1), ticks, width), list(range(lo, hi + 1))
                )
                costs.append(len(ticks))
            self.assertEqual(max(costs), scenario(9, width, error)["reads"])
        stale = live(0)["predictedStartPlusDelay"]
        self.assertEqual(sum(map(len, stale["0"])), 24)
        self.assertEqual(sum(map(len, stale["1"])), 25)
        self.assertEqual(scenario(9, 3, 4)["reads"], 3)

    def test_break_even_at_and_after_threshold(self):
        for row in report()["day"]:
            n, width, blind = row["possibleStarts"], row["width"], row["blindWorst"]
            for bound in row["targets"]:
                fixed, goal = bound["fixed"], bound["goal"]
                e = bound["maxError"]
                if e is None:
                    self.assertLess(blind + fixed, goal * (1 + fixed))
                    continue
                a, b = (scenario(n, width, i)["reads"] for i in (e, e + 1))
                self.assertGreaterEqual(blind + fixed, goal * (a + fixed))
                self.assertLess(blind + fixed, goal * (b + fixed))
                missing = Fraction(bound["knownMissingFraction"])
                self.assertEqual(
                    blind + fixed, goal * (fixed + 1 + missing * (blind - 1))
                )

    def test_exhausted_window(self):
        with self.assertRaises(ValueError):
            plan(1, 9, 0)
