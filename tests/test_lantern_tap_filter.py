"""Direct threshold counting checks inverse filtering without participant registration."""

import unittest
from itertools import product

from optional import lantern_tap_filter as replay


class Filtering(unittest.TestCase):
    def test_exact_threshold_enumeration(self):
        for values in product((1, 19, 20, 21, 99, 100, 101), repeat=4):
            for rates in replay.MENUS.values():
                caps = {
                    v - (v * rate + 99) // 100 for v in values[:-1] for rate in rates
                }
                self.assertEqual(
                    replay.relevant(values[:-1], values[-1], rates),
                    any(values[-1] <= cap < values[-2] for cap in caps),
                )

    def test_small_rise_between_consecutive_drops(self):
        self.assertTrue(replay.relevant([100, 95, 96], 95, (5,)))
        self.assertFalse(replay.relevant([100, 95, 96], 96, (5,)))
        self.assertFalse(replay.relevant([100], 97, (5,)))
        self.assertTrue(replay.relevant([100], 97, (3, 5)))
        self.assertFalse(replay.relevant([100], 99, (0, 2, 5)))
        self.assertTrue(replay.relevant([100, 101], 100, (0,)))

    def test_unsupported_inputs(self):
        for history, price, cuts in [
            ([], 1, (5,)),
            ([10] * 22, 9, (5,)),
            ([100], True, (5,)),
            ([100], 10, (100,)),
            ([10], 8, ()),
        ]:
            with self.assertRaises(ValueError):
                replay.relevant(history, price, cuts)

    def test_panel(self):
        data = replay.verify()["results"]
        for year, baseline, signals in [("1", 857, 1446), ("2", 563, 998)]:
            self.assertEqual(data[year]["five_signals"], signals)
            self.assertEqual(data[year]["five_target"], baseline)
            self.assertLess(data[year]["four_one_cent"], data[year]["one_cent"])
