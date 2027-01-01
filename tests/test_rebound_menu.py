"""Cross-check fixed discount options without using a price rank or span."""

import unittest
from itertools import product

from optional import rebound_anchor as anchors
from optional import rebound_menu as menu


def brute(path, caps, width):
    positions = set()
    for limit in caps:
        eligible = [i for i, v in enumerate(path) if v is not None and v <= limit]
        for start in range(len(path) + 1):
            for gap in range(width + 1):
                for t in eligible:
                    if not start <= t < start + gap:
                        positions.add(t)
                        break
    return sum(1 << i for i in positions)


class Options(unittest.TestCase):
    def test_all_start_times(self):
        for path in product((None, 0, 1, 2), repeat=5):
            for choices in [[0], [2], [0, 2]]:
                plans = menu.schedules(path, choices)
                for w in (1, 4):
                    self.assertEqual(plans["menu" + str(w)], brute(path, choices, w))
                    self.assertEqual(
                        plans["ceiling" + str(w)],
                        brute(path, range(choices[-1] + 1), w),
                    )

    def test_no_future_data(self):
        path = [100, 99, None, 99, 98, 98, 98, 97]
        for n in range(len(path)):
            for k, mask in menu.schedules(path, [97, 100]).items():
                self.assertEqual(
                    menu.schedules(path[:n], [97, 100])[k], mask & ((1 << n) - 1)
                )

    def test_stricter_private_limit_needs_ceiling(self):
        plans = menu.schedules([100, 100, 99, 99], [100])
        self.assertEqual(plans["menu1"], 3)
        self.assertEqual(plans["ceiling1"], 15)
        self.assertEqual(plans["menu1"] & brute([100, 100, 99, 99], [99], 1), 0)

    def test_shipping_before_rounding(self):
        # 1,999 attracts delivery, so it sets a higher threshold than 2,000.
        self.assertEqual(
            menu.menus([{1: 1999}, {1: 2000}, {1: 0}, {1: 1999}, {}], {1}),
            {1: [1900, 2136]},
        )

    def test_same_ceiling_and_counts_from_two_replays(self):
        result = menu.load()
        summary = menu.check(result)
        old = anchors.load()
        for m, counts in result["months"].items():
            reference = old["months"][m]["often"]["policies"]["five"]
            for k in ("posts", "attempts"):
                self.assertEqual(counts[k + "_ceiling1"], reference[k])
        self.assertEqual(
            [
                summary["attempts_" + k] + 30135
                for k in ("ceiling1", "menu1", "ceiling4", "menu4")
            ],
            [33013, 32799, 35849, 35413],
        )
        self.assertEqual(
            [summary[k] for k in ("series", "multiple", "choices")], [6747, 266, 7016]
        )
