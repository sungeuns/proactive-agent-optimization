"""Independent checks for reservation timing, deduplication and loss controls."""

import unittest
from copy import deepcopy
from itertools import combinations, product

from optional import lantern_latch_pulse_gap_reserve as reserve

W = reserve.early.WEEK
D = reserve.early.DAY


def trial(path, mode="now"):
    row = reserve.blank()
    reserve.score({mode: row}, path, 100, 0)
    return row


class Reserve(unittest.TestCase):
    def test_exhaustive_prefix_is_causal_and_equal_seconds_collapse(self):
        ticks = (1, 10, W // 3, W // 2, 2 * W // 3, W - 1)
        for n in range(7):
            for signals in combinations(ticks, n):
                for k in (0, 1, 2, 4):
                    times, overlap = reserve.schedule(signals, k)
                    self.assertEqual(len(times), len(set(times)))
                    self.assertLessEqual(len(times), 4)
                    self.assertEqual(len(times) + overlap, k + min(n, 4 - k))
                    for bound in ticks:
                        prefix, _ = reserve.schedule(
                            [t for t in signals if t <= bound], k
                        )
                        self.assertEqual(
                            [t for t in prefix if t <= bound],
                            [t for t in times if t <= bound],
                        )
        self.assertEqual(
            reserve.schedule([W // 3, 2 * W // 3, W - 1], 2), ((W // 3, 2 * W // 3), 2)
        )

    def test_exhaustive_disjoint_events_with_a_weekly_close(self):
        ticks = (0, 1, 2, W // 3, W // 2, 2 * W // 3, W - 1, W)
        for prices in product((99, 101), repeat=len(ticks)):
            path = list(zip(ticks, prices, strict=True))
            row = trial(path)
            entries = [i for i in range(1, len(ticks)) if prices[i] < prices[i - 1]]
            ended = [i for i in entries if 101 in prices[i:]]
            self.assertEqual(len(ended), row["episodes"] - row["close"])
            for name, k in reserve.SLOTS.items():
                selected = {W * i // (k + 1) for i in range(1, k + 1)}
                selected.update(ticks[i] for i in entries[: 4 - k] if ticks[i] < W)
                recovered = sum(
                    any(ticks[i] <= t < ticks[prices.index(101, i)] for t in selected)
                    for i in ended
                )
                arm = row["arms"][name]
                self.assertEqual(
                    (arm["wakes"], arm["recovered"]), (len(selected), recovered)
                )

    def test_outage_can_reverse_ranking(self):
        path = [(0, 110), (2 * D, 100), (3 * D, 101)]
        for mode in ("lost", "off"):
            row = trial(path, mode)
            self.assertEqual((row["sent"], row["received"]), (1, 0))
            self.assertEqual(row["arms"]["reserve2"]["recovered"], 1)
            self.assertEqual(row["arms"]["private"]["recovered"], 0)
        perfect = trial(
            [
                (0, 110),
                (1, 99),
                (2, 101),
                (3, 99),
                (4, 101),
                (5, 99),
                (6, 101),
                (7, 99),
                (8, 101),
            ]
        )
        self.assertEqual(
            [
                perfect["arms"][name]["recovered"]
                for name in ("private", "reserve1", "reserve2", "fixed")
            ],
            [4, 3, 2, 0],
        )

    def test_pinned_sweep_and_transport_tradeoff(self):
        doc = reserve.read()
        for mode, expected in {
            "now": (4981, 4831, 4681),
            "m10": (4959, 4809, 4659),
            "h6": (4731, 4613, 4500),
            "lost": (4135, 4194, 4317),
            "h6_lost": (3935, 4022, 4183),
            "off": (0, 1050, 2623),
        }.items():
            r = reserve.totals(doc, mode)
            self.assertEqual((r["sent"], r["close"], r["ended"]), (237542, 11728, 5383))
            self.assertEqual(r["sent"], r["received"] + r["lost"])
            self.assertEqual(r["arms"]["fixed"]["recovered"], 3762)
            for name, n in zip(
                ("private", "reserve1", "reserve2"), expected, strict=True
            ):
                a = r["arms"][name]
                self.assertEqual(a["recovered"], n)
                self.assertEqual(a["missed"], 5383 - n)
                self.assertAlmostEqual(a["break_even"] * r["sent"] + a["wakes"], 837024)

    def test_reject_overclaim_spurious_receipt_and_hidden_overlap(self):
        doc = reserve.read()
        for mode, name, key, value in (
            ("now", "reserve2", "recovered", 10**6),
            ("now", "fixed", "overlap", 1),
            ("off", "private", "wakes", 1),
            ("off", "reserve2", "recovered", 10**6),
            ("lost", None, "received", 0),
        ):
            bad = deepcopy(doc)
            row = bad["panels"]["2024"][mode]
            target = row if name is None else row["arms"][name]
            target[key] = value
            with (
                self.subTest(mode=mode, name=name, key=key),
                self.assertRaises(ValueError),
            ):
                reserve.check(bad)
