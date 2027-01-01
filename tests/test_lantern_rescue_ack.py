import unittest
from copy import deepcopy
from fractions import Fraction
from itertools import product

from optional import lantern_rescue_ack as a


class Receipts(unittest.TestCase):
    def test_exact_counts_over_all_receipt_paths(self):
        for losses in product((True, False), repeat=3):
            data = [(1, 120, losses[0])]
            hit, checks, attempts, replies = a.run(data, [losses[1:]], 80, 95, 2, False)
            self.assertEqual((hit, checks), (80, 0))
            for p in (0, Fraction(1, 10), Fraction(1, 2), 1):
                total = ack = 0
                for invisible in product((True, False), repeat=3):
                    weight = p ** sum(invisible) * (1 - p) ** (3 - sum(invisible))
                    for missed, dropped in zip(losses, invisible, strict=True):
                        total += weight
                        if not missed:
                            ack += weight
                            if not dropped:
                                break
                for key, value, reference in (
                    ("t", attempts, total),
                    ("r", replies, ack),
                ):
                    counts = {f"{key}{i}": v for i, v in enumerate(value)}
                    self.assertEqual(a.expected(counts, key, p), reference)

    def test_close_and_current_price(self):
        retry = [(False, False)]
        change = [(20, 80, True)]
        self.assertEqual(
            a.run(change, retry, 55, 95, 2, False), (55, 0, [2, 0, 0], [1, 0, 0])
        )
        self.assertEqual(a.run(change, retry, 56, 95, 2, False)[:2], (55, 1))
        self.assertEqual(
            a.run(change, retry, 120, 95, 2, True), (120, 0, [3, 0, 0], [0, 0, 0])
        )
        # Later full-price data arrives before the original signal can recover.
        self.assertEqual(
            a.run([*change, (30, 120, False)], retry * 2, 100, 95, 2, False)[:2],
            (100, 0),
        )
        self.assertEqual(
            a.run([*change, (54, 120, False)], retry * 2, 100, 95, 2, False)[:2],
            (100, 1),
        )

    def test_stop_on_first_success(self):
        c = [(1, 89, False), (6, 94, True)]
        self.assertEqual(
            a.run(c, [(False, False)] * 2, 101, 95, 2, False),
            (6, 1, [2, 0, 0], [1, 0, 0]),
        )
        for lost in (False, True):
            for mask in product((False, True), repeat=4):
                pairs = [mask[0:2], mask[2:]]
                signal = [(1, 80, lost), (30, 84, not lost)]
                native = a.f.resend(signal, pairs, 140, 95, False)
                now = a.run(signal, pairs, 140, 95, 2, False)
                self.assertEqual(
                    (native[0], native[2], native[3]), (now[0], now[1], sum(now[2]))
                )

    def test_costs(self):
        doc = a.load()
        result = a.summary(doc)
        self.assertEqual(result["two"]["gain"], 4622)
        self.assertEqual(result["shared"]["gain"], 0)
        self.assertEqual(result["timer"]["gain"], 4504)
        self.assertEqual(result["two"]["cost"]["1"][2], 96482)
        self.assertLess(result["two"]["cost"]["0.1"][2] * 100, result["timer"]["cost"])
        self.assertGreater(
            result["two"]["cost"]["0.1"][3] * 100, result["timer"]["cost"]
        )
        for field in ("t0", "r1", "before_return", "extra"):
            mutated = deepcopy(doc)
            mutated["parts"]["nov"]["two"][field] += 1
            with self.assertRaises(ValueError):
                a.verify(mutated)
