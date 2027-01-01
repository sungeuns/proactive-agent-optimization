"""Compare the future-aware bound to direct enumeration of all read subsets."""

import random
import unittest
from itertools import combinations, product

from optional import lantern_latch_pulse_pace_oracle as oracle


def brute_force(block, caps, anchor):
    # For each read date, identify active runs by their last unaffordable day.
    active = []
    for t in range(anchor, len(block[0])):
        seen = set()
        for sku, (path, cap) in enumerate(zip(block, caps, strict=True)):
            if cap is None or path[t] > cap:
                continue
            for i in range(t - 1, anchor - 2, -1):
                if path[i] > cap:
                    seen.add((sku, i))
                    break
        active.append(seen)
    result = [0]
    for n in range(1, len(active) + 1):
        best = max(len(set().union(*choices)) for choices in combinations(active, n))
        result.append(max(result[-1], best))
    return tuple(result)


class Oracle(unittest.TestCase):
    def test_all_short_paired_histories_masks_anchors_and_budgets(self):
        paths = list(product((5, 6), repeat=5))
        for block in product(paths, repeat=2):
            for caps in ((5, 5), (5, None), (None, 5)):
                for anchor in range(1, 6):
                    expected = brute_force(block, caps, anchor)
                    self.assertEqual(
                        oracle.curve(block, caps, anchor, 5 - anchor), expected
                    )
                    for budget, value in enumerate(expected):
                        self.assertEqual(
                            oracle.bound(block, caps, anchor, budget), value
                        )

    def test_seeded_against_brute_force_with_varied_caps(self):
        rng = random.Random(189)
        for _ in range(100):
            block = [[rng.randint(1, 7) for _ in range(9)] for _ in range(10)]
            caps = [rng.choice((None, 2, 4, 6)) for _ in block]
            anchor = rng.randint(1, 4)
            expected = brute_force(block, caps, anchor)
            for budget in range(len(expected)):
                self.assertEqual(
                    oracle.curve(block, caps, anchor, budget), expected[: budget + 1]
                )

    def test_best_read_may_be_before_last_tick(self):
        # Two one-tick runs coincide, one long run spans both possible points,
        # and a fourth run starts only on the final tick.
        block = [[9, 4, 8], [7, 5, 6], [6, 5, 5], [6, 6, 5]]
        self.assertEqual(oracle.curve(block, [5] * 4, 1, 3), (0, 3, 4, 4))
        self.assertEqual(oracle.bound(block, [5] * 4, 1, 1), 3)
        self.assertEqual(oracle.bound(block, [5] * 4, 1, 10**9), 4)

    def test_preexisting_run_reentry_and_skipped_products(self):
        paths = [[7, 4, 5, 9, 5, 5, 8, 5], [6, 1, 8, 2, 8, 1, 8, 2]]
        self.assertEqual(oracle.curve(paths, [5, None], 2, 4), (0, 1, 2, 2, 2))
        self.assertEqual(oracle.curve(paths, [5, None], 1, 3), (0, 1, 2, 3))
        self.assertEqual(oracle.curve(paths, [None, None], 1, 3), (0, 0, 0, 0))
        self.assertEqual(oracle.curve(paths, [5, 5], 8, 2), (0, 0, 0))
        self.assertEqual(oracle.bound([[1]], [1], 1, 4), 0)
        self.assertEqual(oracle.curve([[10, 5]], [5], 1, 0), (0,))

    def test_invalid_inputs_even_when_zero_budget_or_unwatched(self):
        examples = (
            (None, [1], 1, 1),
            ([], [], 1, 1),
            ([[]], [1], 1, 1),
            ([[2, 1], [2]], [1, 1], 1, 0),
            ([[2, 1]], [], 1, 1),
            ([[2]], None, 1, 1),
            ([[2], None], [1, None], 1, 0),
            ([None], [1], 1, 0),
        )
        for func in (oracle.curve, oracle.bound):
            for args in examples:
                with self.subTest(args=args), self.assertRaises(ValueError):
                    func(*args)
            for bad in (True, 2.0, "2", None):
                with self.assertRaises(ValueError):
                    func([[bad, 1]], [None], 1, 0)
                with self.assertRaises(ValueError):
                    func([[2, 1]], [1], 1, bad)
            for bad in (True, 1.0, "1", -1, 0):
                with self.assertRaises(ValueError):
                    func([[2, 1]], [bad], 1, 1)
            for bad in (True, 1.0, "1", None, -1, 0, 3):
                with self.assertRaises(ValueError):
                    func([[2, 1]], [1], bad, 1)
            with self.assertRaises(ValueError):
                func([[2, 1]], [1], 1, -1)
