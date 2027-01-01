import hashlib
import json
import unittest
from unittest.mock import patch

from optional import when_groups as g
from tools.sale_times import Invalid


class WhenGroups(unittest.TestCase):
    def test_no_future_and_same_store(self):
        catalog = {i: (i // 9, i % 9) for i in range(27)}
        start = {k: 10 for k in catalog if k != 26}
        batches = list(g.assign("2025-07", catalog, start))
        self.assertEqual(len(batches), 3)
        self.assertEqual(
            batches, list(g.assign("2025-07", catalog, dict(reversed(start.items()))))
        )
        self.assertEqual(len({i for batch in batches for i, _ in batch}), 15)
        for group in batches:
            self.assertEqual(len(group), 5)
            self.assertEqual(len({catalog[k][0] for k, _ in group}), 1)
            self.assertTrue(all(k in start for k, _ in group))

    def test_empty_and_unreachable_intervals(self):
        empty = tuple(g.bits(times) for times in [[7], [5, 10], [3, 6, 9, 12]])
        self.assertEqual(g.solve(()), empty)
        self.assertEqual(g.solve(((0, 1), (15, 16))), empty)
        self.assertEqual(g.solve(((1, 2),))[0], 1)
        self.assertEqual(g.solve(((14, 15),))[0], 1 << 13)
        self.assertEqual(g.interval(g.bits([4, 5, 6])), (4, 7))
        self.assertEqual(g.solve(((1, 3), (2, 5), (3, 6)))[0], 8)

    def test_prefix_first_visit_and_unannounced_products(self):
        catalog = {k: (5, k) for k in range(5)}
        baseline = {k: 100 for k in catalog}
        days = [{} for _ in range(30)]
        days[15] = baseline
        for k, t in enumerate([16, 17, 23, 28, 29]):
            days[t][k] = 80
        d = g.measure("2026-11", catalog, days, {})
        self.assertEqual(d["groups"], 1)
        self.assertEqual(d["eligible"], 5)
        for n in g.BUDGETS:
            row = d["scores"][str(n)]
            self.assertEqual(row["exact"]["first"], n)
            self.assertEqual(row["exact"]["missing"], 4 * n)
            self.assertEqual(d["fixed"][str(n)]["episode"]["best"], n)
            self.assertEqual(row["none"]["first"], 0)
        runs = [1, 1, 1, 2, 2]
        plans = g.schedules(runs, [False, False, False, True, False], {})
        self.assertEqual(plans["half"][0], 2)
        self.assertEqual(plans["exact"][0], 1)
        self.assertEqual(plans["after"][0], 2)

    def test_greedy_is_not_optimal(self):
        windows = ((1, 3), (2, 6), (4, 9), (4, 10), (8, 11))
        spans = [g.bits(range(*pair)) for pair in windows]
        selected = g.solve(windows)[1]
        rough = g.greedy(spans)[1]
        self.assertEqual(sum(bool(selected & m) for m in spans), 5)
        self.assertEqual(sum(bool(rough & m) for m in spans), 4)

    def test_secondary_start_requires_actual_announced_date(self):
        old, new = g.solutions(((2, 11),))
        self.assertEqual(old[0], 1 << 6)
        self.assertEqual(new[0], 1 << 1)
        self.assertEqual(g.solutions(((0, 11),))[1][0], 1 << 6)
        self.assertEqual(g.solutions(((2, 10), (3, 12)))[1][0], 1 << 2)

    def test_offline_and_independent_bounds(self):
        raw = g.OUT.read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), g.PIN)
        with patch.object(g, "build", side_effect=AssertionError):
            d = g.verify(json.loads(raw))
        self.assertGreater(d["windows"], 100)
        d["months"]["2026-08"]["scores"]["1"]["exact"]["episode"] = 0
        d["total"] = g.base.totals(d["months"])
        with self.assertRaises(Invalid):
            g.verify(d)
