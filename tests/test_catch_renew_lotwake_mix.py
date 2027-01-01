"""Verify the synthetic weights and avoid hidden/empty-baseline comparisons."""

import json
import unittest
from fractions import Fraction as Q

from optional import catch_renew_lotwake_mix as mix


class Mix(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(mix.study.OUT.read_bytes())
        cls.grid = mix.rates(cls.data["cutoff"]["cases"], 500)

    def test_no_readiness(self):
        a, b, c, d = mix.estimate(self.grid, Q(4, 5), Q(1, 10), Q(0))
        self.assertEqual([a, b], [c, d])

    def test_in_bounds(self):
        for bad in (Q(-1), Q(11, 10), 0.5, True):
            with self.assertRaises((ValueError, AssertionError, RuntimeError)):
                mix.estimate(self.grid, bad, Q(0), Q(0))

    def test_equal_weight_rebuild(self):
        result = mix.report()
        self.assertEqual(json.loads(mix.OUT.read_bytes()), result)
        for phase, rows in result.items():
            self.assertEqual(len(rows), 576)
            for threshold in (250, 500, 750):
                samples = [
                    row for row in rows if row[:4] == [threshold, "1/7", "1/3", "1"]
                ]
                self.assertEqual(len(samples), 1)
                counts = [Q(v) * 42 for v in samples[0][4]]
                self.assertEqual(
                    counts,
                    [
                        self.data[phase]["screens"]["lanes"][k]["timely"][
                            str(threshold)
                        ]
                        for k in mix.study.LANES
                    ],
                )

    def test_undefined(self):
        for rows in json.loads(mix.OUT.read_bytes()).values():
            for _, _, _, _, cells, ratio in rows:
                self.assertEqual(ratio is None, Q(cells[0]) == 0)
