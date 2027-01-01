"""Matched follow-up budgets without opening ignored PriceCatcher inputs."""

import unittest
from fractions import Fraction

from optional import catch_renew_watchtray_cost as c


def replay(*prices):
    data = [(i * 1440, p, ()) for i, p in enumerate((120, 90, *prices))]
    seq, _ = c.prior.replay(data, 100)
    b = c.blank()
    c.samples(seq, 100, b)
    return b


class WatchTrayCost(unittest.TestCase):
    def test_first_followup_and_end_of_window(self):
        b = replay(110, 90)
        self.assertEqual(b["history14"]["hit"], 1)
        self.assertEqual(b["current14"]["hit"], 0)
        self.assertEqual(b["advance"]["reads"], 2)
        self.assertEqual(b["extra"]["reads"], 3)
        self.assertEqual(b["extra"]["hit"], 1)
        self.assertEqual(b["pair"]["reads"], 4)
        self.assertEqual(b["pair"]["hit"], 1)
        # First close on day 28, so no promotion or extra read is possible.
        for v in replay().values():
            self.assertEqual((v["eligible"], v["reads"], v["hit"]), (0, 0, 0))

    def test_one_movable_future_slot_and_hidden_gap(self):
        b = replay(120, 90, *([0] * 12), 90)
        self.assertEqual(b["current14"]["gap"], 1)
        self.assertEqual(b["advance"]["reads"], b["current14"]["reads"])
        self.assertEqual(b["advance"]["moved"], 1)
        self.assertEqual(b["advance"]["hit"], 1)
        self.assertEqual(b["history14"]["gap"], 0)
        self.assertEqual(b["history14"]["hit"], 1)

    def test_exact_daily_enumeration(self):
        prices = [
            120,
            90,
            80,
            0,
            90,
            120,
            85,
            110,
            90,
            80,
            0,
            90,
            110,
            90,
            90,
            80,
            75,
            120,
            100,
        ]
        b = replay(*prices)
        for step in (14, 10, 9, 7, 3):
            hits = gaps = visits = 0
            for phase in range(1, step + 1):
                previous = 90
                for i in range(phase - 1, len(prices), step):
                    visits += 1
                    p = prices[i]
                    if previous > 100 and 0 < p <= 100:
                        k = i - 1
                        while k >= 0 and 0 < prices[k] <= 100:
                            k -= 1
                        if prices[k] == 0:
                            gaps += 1
                        else:
                            hits += 1
                    previous = p
            v = b[f"current{step}"]
            self.assertEqual((v["reads"], v["hit"], v["gap"]), (visits, hits, gaps))

    def test_frozen_matched_mean_bytes(self):
        data = c.frozen()
        for rates in data["months"].values():
            for b in rates.values():
                h = b["history14"]
                weight, mix = c.matched(b)
                self.assertEqual(mix["bytes"], Fraction(h["bytes"], 14))
                self.assertEqual(mix["reads"] * 10, mix["bytes"])
                self.assertTrue(0 < weight < 1)
                self.assertEqual(b["pair"]["gap"], 0)
                self.assertEqual(b["advance"]["gap"], 0)
        b = data["months"]["2026-12"]["90"]
        self.assertEqual(b["daily"]["eligible"], 6873)
        self.assertEqual(
            (b["history14"]["hit"], b["history14"]["first"], b["current14"]["hit"]),
            (19341, 15394, 1615),
        )
