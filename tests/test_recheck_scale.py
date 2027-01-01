import shutil
import unittest
from fractions import Fraction
from itertools import combinations

from optional import recheck_scale as r


class RecheckScale(unittest.TestCase):
    def test_exact_distributions_by_enumeration(self):
        for n in range(1, 13):
            for k in range(n + 1):
                sets = list(combinations(range(n), k))
                starts = [
                    next((i + 1 for i in range(n) if i in chosen), n) for chosen in sets
                ]
                blocks = [
                    j
                    for j, chosen in zip(starts, sets, strict=True)
                    if not chosen or chosen[-1] - chosen[0] == k - 1
                ]
                self.assertEqual(
                    r.ranks(n, k),
                    {
                        "first": min(starts),
                        "last": max(starts),
                        "uniform": Fraction(sum(starts), len(starts)),
                        "block": Fraction(sum(blocks), len(blocks)),
                    },
                )

    def test_budget_and_all_masks(self):
        data = r.load()["results"]
        seven = data["seven"]
        self.assertEqual((seven["trials"], seven["successes"]), (254, 127))
        self.assertEqual(seven["totals"]["1"], [[382, 255], [638, 511]])
        self.assertEqual(seven["totals"]["5"], [[1398, 763], [2166, 1531]])
        self.assertEqual(r.ranks(0, 0)["last"], 0)
        self.assertEqual(r.totals(1, 5, 0, 0), (1, 1))
        with self.assertRaises(ValueError):
            r.ranks(20, 21)

    def test_thresholds_are_tight(self):
        for cart in (1, 4, 5):
            for base in (1, 2 + cart, 10, 101):
                for target in (10, 100):
                    for present in (0, 1):
                        mark = r.threshold(base, cart, target, present)
                        self.assertGreaterEqual(
                            base + cart * mark, target * (base + cart * present)
                        )
                        self.assertLess(
                            base + cart * (mark - 1), target * (base + cart * present)
                        )
        for cost, late, early in [(1, 19, 37), (4, 13, 24), (5, 12, 23)]:
            self.assertEqual(r.threshold(1, cost, 10, True), late)
            self.assertEqual(r.threshold(2 + cost, cost, 10, True), early)
            self.assertGreater(r.threshold(1, cost, 100, True), 100)
            self.assertGreater(r.threshold(2 + cost, cost, 100, False), 100)

    def test_common_acquisition_and_information_parity(self):
        self.assertEqual(r.common(100, 1, width=10), 10)
        self.assertEqual(r.common(11, 5, width=10, early=True, capture=True), 20)
        self.assertEqual(r.totals(1, 1, 100, 1, same=True), (2, 2))
        self.assertEqual(r.totals(1, 1, 100, 0, same=True), (1, 1))
        self.assertEqual(r.totals(1, 1, 100, 0), (101, 1))
        with self.assertRaises(ValueError):
            r.common(101, 1)

    @unittest.skipUnless(
        shutil.which("node"), "Node.js needed for the live planner check"
    )
    def test_real_planner_boundaries_and_missing_signal(self):
        checks = r.probe()
        self.assertEqual(checks, r.load()["checks"])
        self.assertEqual(checks["exercise"]["last"]["id"], 100)
        self.assertEqual(checks["exercise"]["unknown"], "hold")
        self.assertEqual(checks["exercise"]["ineligible"], "outside")
