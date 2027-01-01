"""Synthetic controls for the same-cohort scheduling replay."""

import json
import unittest
from itertools import product

from optional import catch_renew_encore_wake as replay


class WeeklyChecks(unittest.TestCase):
    def simulate(self, series):
        return replay.measure([100] * 7 + [90] + list(series))

    def test_same_first_read(self):
        self.assertIsNone(replay.measure([100, 90, 90, 90, 90, 90, 90, 100]))
        self.assertEqual(self.simulate([101, 90])[:4], (1, 0, 1, 0))

    def test_sparsity_and_latency(self):
        n, b, t, f, r = self.simulate([100, 90, -1, 100, 100, 100, 100])
        self.assertEqual((n, b, t, f), (1, 1, 0, 0))
        self.assertEqual(r["drop"][:3], (1, 1, 0))
        self.assertEqual(r["drop_late"][0:4], (0, 0, 0, 0))
        self.assertEqual(r["observed"][0:4], (0, 0, 0, 1))
        self.assertEqual(r["d7"][:3], (0, 0, 0))

    def test_spending_early_can_lose(self):
        r = self.simulate([88, 87, 100, 100, 100, 100, 90])[4]
        self.assertEqual(r["drop"][:3], (0, 0, 1))
        self.assertEqual(r["cross"][:3], (1, 0, 0))

    def test_two_episodes_in_a_week_and_no_repeats(self):
        series = [100, 94, 101, 93, 91, 90, 89] + [89] * 7
        later, b, t, f, r = self.simulate(series)
        self.assertEqual((later, b, t, f), (2, 2, 0, 2))
        self.assertEqual(r["cross"][:3], (2, 1, 0))
        self.assertEqual(r["d7"][0], 1)
        self.assertEqual(r["cross"][6], 1)
        self.assertEqual(r["cross"][4], 2)

    def test_all_weekly_paths(self):
        for days in product((-1, 90, 100), repeat=7):
            n, b, tail, _, scores = self.simulate(days)
            self.assertEqual((b, tail), (1, 0))
            self.assertEqual(scores["cross"][0], int(n > 0))
            for v in scores.values():
                self.assertLessEqual(v[0], v[3])
                self.assertEqual(v[0], scores["d7"][0] + v[1] - v[2])

    def test_archived(self):
        data = json.loads(replay.OUT.read_bytes())
        replay.verify(data)
        self.assertEqual(data["q2"]["arms"]["drop"]["found"], 34905)
        self.assertEqual(data["q2"]["arms"]["cross_late"]["found"], 30106)
