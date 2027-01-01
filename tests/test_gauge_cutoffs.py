"""Check the threshold optimizer against direct enumeration and held-out quotes."""

import json
import unittest
from itertools import combinations, combinations_with_replacement, pairwise

from optional import gauge_cutoffs as g


def brute(intervals, grid, k, gap):
    options = []
    for chosen in combinations(grid, k):
        if any(b - a < gap for a, b in pairwise(chosen)):
            continue
        n = sum(any(lo <= t <= hi for t in chosen) for lo, hi in intervals)
        options.append((-n, chosen))
    low, choice = min(options)
    return -low, choice


class PublicCutoffTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = g.limits.source
        cls.report = json.loads(g.OUT.read_text())
        cls.stores = [
            g.histories(shop, seller)
            for shop, seller in zip(
                cls.source.load()["shops"], cls.source.lab.load()["shops"], strict=True
            )
        ]

    def test_exhaustive_interval_scores_and_ties(self):
        grid = tuple(range(4))
        kinds = tuple(combinations_with_replacement(grid, 2))
        for intervals in combinations_with_replacement(kinds, 3):
            for gap in (1, 2):
                answers = g.optimal(intervals, grid, (1, 2), gap)
                for k, answer in answers.items():
                    self.assertEqual(answer, brute(intervals, grid, k, gap))
        cuts = (0, 3, 7, 8)
        events = [(-2, 0), (1, 7), (2, 4), (4, 9), (2, 3)]
        self.assertEqual(g.optimal(events, cuts, (2,), 1)[2], brute(events, cuts, 2, 1))

    def test_one_won_disclosure_and_threshold_boundaries(self):
        self.assertEqual(
            [g.signal(t, g.POINTS) for t in range(9998, 10003)], [0, 0, 1, 2, 3]
        )
        values = [v for shop in self.stores for _, _, prices, _ in shop for v in prices]
        self.assertEqual((values.count(10000), values.count(10001)), (7, 22))
        self.assertEqual(self.report["methods"]["three"]["sum"]["exact"], 29)

    def test_training_thresholds_are_applied_to_the_other_shop(self):
        for s, shop in enumerate(self.stores):
            labels = g.training(shop)
            for gap in (1, 2):
                for k, (n, chosen) in g.optimal(labels, g.GRID, g.COUNTS, gap).items():
                    method = self.report["methods"][f"transfer_{gap}_{k}"]
                    self.assertEqual(method["AB"[1 - s]]["thresholds"], list(chosen))
                    self.assertEqual(method["training_first"][s], n)
                    self.assertEqual(
                        n, sum(any(lo <= t <= hi for t in chosen) for lo, hi in labels)
                    )
                    self.assertTrue(all(b - a >= gap for a, b in pairwise(chosen)))

    def test_center_and_neighbors_are_not_interchangeable(self):
        by = {row[0]: row[1:] for row in self.report["three_by_budget"]}
        self.assertEqual(len(by), 101)
        self.assertEqual(by[9998], [96, 96, 0, 0])
        self.assertEqual(by[9999], [96, 96, 96, 0])
        self.assertEqual(by[10002], [92, 92, 89, 3])
        for key in ("three", "anchored_8", "anchored_16"):
            self.assertEqual(self.report["methods"][key]["sum"]["center"]["first"], 286)
        for method in self.report["methods"].values():
            self.assertEqual(method["sum"]["all"]["over"], 0)

    def test_full_replay(self):
        self.assertEqual(g.replay(), self.report)
