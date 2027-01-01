"""Exercise public scan masks, loss correlation and local qualification independently."""

import json
import unittest
from itertools import product

from optional import carry_market as market
from tools.sale_times import Invalid


class CarryMarket(unittest.TestCase):
    def test_all_successive_periods_and_delivery_masks(self):
        for goal in range(256):
            eligible = {i for i in range(8) if goal & (1 << i)}
            start = min(eligible, default=8)
            end = start
            while end in eligible:
                end += 1
            run = set(range(start, end))
            self.assertEqual(market.first_run(goal), sum(1 << i for i in run))
            for sent in range(256):
                for lag in (0, 1):
                    checked = stale = 0
                    seen = None
                    for t in range(8 - lag):
                        if t not in eligible or not sent & (1 << t):
                            continue
                        checked += 1
                        if t + lag in eligible:
                            seen = t + lag
                            break
                        stale += 1
                    expected = (
                        int(seen == start),
                        int(seen in run),
                        int(seen is not None),
                        checked,
                        stale,
                    )
                    self.assertEqual(market.score(goal, sent, lag), expected)

    def test_first_valid_drop_survives_a_gap_and_rebound(self):
        values = [100, 110, None, 99, 95, None, 80, 82, 75]
        self.assertEqual(market.path(values), (237, 172, 160))
        for prices in product((None, 45, 80, 81, 90, 104), repeat=4):
            v, c, g = market.path([100, *prices, *([None] * 4)])
            self.assertEqual(c & v, c)
            self.assertEqual((g & -g) & c, g & -g)

    def test_echo_does_not_restore_stale_prices(self):
        self.assertEqual(market.transport(1, 1, 1)[:5], (1, 1, 1, 1, 1))
        self.assertEqual(market.transport(255, 1, 1)[:5], (1, 1, 1, 3, 255))
        self.assertEqual(market.transport(255, 1, 5)[:5], (1, 1, 5, 3, 255))
        self.assertEqual(market.transport(255, 1, 3)[:5], (1, 3, 3, 3, 255))
        self.assertEqual(market.transport(255, 128, 128)[:5], (128, 128, 128, 128, 255))

    def test_region_surge_repeats_only_those_cuts(self):
        rows = [(255, 8, 8)] + [(255, 0, 0)] * 9
        self.assertEqual(market.widespread(rows), 8)
        self.assertEqual(market.widespread([*rows, (255, 0, 0)]), 0)
        self.assertEqual(market.widespread([]), 0)
        self.assertEqual(market.transport(255, 10, 10, 8)[-1], 26)
        self.assertEqual(market.transport(10, 10, 10, 8)[-1], 10)

    def test_same_group_drop_lost_together(self):
        rows = [(255, 8, 248), (255, 8, 248), (255, 32, 224)]
        counts = [[0] * 4 for _ in market.METHODS]
        freqs = [market.Counter() for _ in counts]
        market.group(rows, 8, counts, freqs)
        self.assertEqual(counts[0], [2, 3, 1, 1])
        self.assertEqual(counts[2], [2, 6, 1, 1])
        self.assertEqual(counts[3], [4, 6, 1, 1])
        self.assertEqual(freqs[2][248, 40, 8], 2)
        self.assertEqual(market.outcomes(248, 40, 8)[1], (0, 1, 1, 1, 0))

    def test_new_episode_and_stale_recheck_are_separate(self):
        self.assertEqual(market.score(13, 5, 1), (0, 0, 1, 2, 1))
        self.assertEqual(market.score(13, 5, 0), (1, 1, 1, 1, 0))
        self.assertEqual(market.score(128, 128, 1), (0, 0, 0, 0, 0))

    def test_preserved_experiment_references_and_bounds(self):
        raw = market.OUT.read_bytes()
        self.assertEqual(market.digest(raw), market.PIN)
        data = json.loads(raw)
        market.validate(data)
        p = data["panels"]["winter"]["data"]["5"]["methods"]["echo"]["scores"]["peak"]
        p["episode"] = p["ever"] + 1
        with self.assertRaises(Invalid):
            market.validate(data)
