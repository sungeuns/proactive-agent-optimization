"""Independent checks of muted-episode accounting across sparse and dense reads."""

import itertools
import unittest
from collections import Counter

from optional import catch_renew_watchtray_prior as m


def check_path(values, step=1, terms=None):
    if terms is None:
        terms = [()] * len(values)
    points = [(i * m.DAY, v, terms[i]) for i, v in enumerate(values)]
    seq, events = m.replay(points, 100)
    stats = {"events": Counter(), "arms": m.spending()}
    m.score(seq, 100, step, stats, events)
    return stats["events"], stats["arms"]


class TestDismiss(unittest.TestCase):
    def test_equal_return_changed_inside(self):
        events, arms = check_path([120, 99, 98, 97, 120, 99, 99])
        self.assertEqual((events["new"], events["sameAsPrior"]), (1, 1))
        self.assertEqual(arms["price"]["hit"], 0)
        self.assertEqual(arms["price"]["duplicate"], 2)
        self.assertEqual(arms["lastPrice"]["hit"], 1)
        self.assertEqual(arms["lastPrice"]["small"], 2)
        self.assertEqual(arms["withHistory"]["hit"], 1)
        self.assertEqual(arms["withHistory"]["duplicate"], 0)

    def test_identical_price_edited_conditions(self):
        _, a = check_path([101, 99, 99, 101, 99], terms=[(), (5,), (6,), (), (5,)])
        self.assertEqual(a["fields"]["duplicate"], 1)
        self.assertEqual(a["price"]["duplicate"], 0)
        self.assertEqual(a["fields"]["hit"], 0)
        self.assertEqual(a["withHistory"]["hit"], 1)

    def test_gap_and_stock_do_not_count_as_price_entry(self):
        z, a = check_path([120, 99, -1, 99, 0, 99, 120, 99])
        self.assertEqual((z["new"], z["off"], z["gap"]), (1, 1, 1))
        self.assertEqual(a["changes"]["afterGap"], 1)
        self.assertEqual(a["changes"]["afterOff"], 1)
        self.assertEqual(a["includeOff"]["afterOff"], 1)
        self.assertEqual(a["withHistory"]["hit"], 1)
        self.assertEqual(a["withHistory"]["afterGap"], 0)

    def test_cooldown_can_win_or_lose_at_boundary(self):
        _, early = check_path([110, 99, 105, 99, 103])
        _, edge = check_path([110, 99] + [105] * 6 + [99])
        self.assertEqual(early["day7"]["hit"], 0)
        self.assertEqual(edge["day7"]["hit"], 1)
        _, late = check_path([110, 99, 105] + [99] * 6)
        self.assertEqual(late["day7"]["late"], 1)
        self.assertEqual(late["change7"]["hit"], 0)

    def test_visible_denominator(self):
        for body in itertools.product((-1, 0, 98, 101), repeat=5):
            sequence = (101, 99, *body)
            entries = [
                i
                for i in range(2, len(sequence))
                if sequence[i - 1] > 100 and 0 < sequence[i] <= 100
            ]
            for step in (1, 2, 3):
                z, a = check_path(sequence, step)
                visits = range(1 + step, len(sequence), step)
                possible = 0
                for i in entries:
                    j = i + 1
                    while j < len(sequence) and 0 < sequence[j] <= 100:
                        j += 1
                    possible += any(i <= k < j for k in visits)
                self.assertEqual(z["new"], len(entries))
                self.assertEqual(z["possible"], possible)
                self.assertEqual(a["withHistory"]["hit"], possible)
                self.assertFalse(a["withHistory"]["duplicate"])

    def test_pinned(self):
        d = m.frozen()
        x = d["groups"]["colesDaily"]["90/1"]
        self.assertEqual(x["events"]["new"], 2751)
        x["arms"]["withHistory"]["hit"] -= 1
        with self.assertRaises(ValueError):
            m.validate(d)
