"""Exact retrospective coverage and causal allocation on synthetic catalogs."""

import json
import unittest
from itertools import combinations, combinations_with_replacement

from tools import lantern_latch_pulse_spare as spare

CAPS = (100,) * 10


def sample(*runs):
    rows = [[110] * 10 for _ in range(25)]
    for item, start, stop, price in runs:
        for tick in range(start, stop):
            rows[tick - 1][item] = price
    return tuple(map(tuple, rows)), CAPS


def brute(intervals, slots, budget):
    options = combinations(slots, min(len(slots), budget))
    scores = [
        (sum(any(a <= t < b for t in plan) for a, b in intervals), plan)
        for plan in options
    ]
    top = max(n for n, _ in scores)
    return top, min(plan for n, plan in scores if n == top)


class Coverage(unittest.TestCase):
    def test_duplicate_intervals_and_sparse_contact_slots_against_enumeration(self):
        possible = list(combinations(range(6, 11), 2))
        for intervals in combinations_with_replacement(possible, 3):
            for slots in ((), (6, 8), (7, 8, 9), (6, 7, 8, 9)):
                for budget in range(5):
                    expected, _ = brute(intervals, slots, budget)
                    self.assertEqual(
                        spare.oracle(list(intervals), slots, budget), expected
                    )
        self.assertEqual(spare.oracle([(6, 7), (6, 7), (7, 8)], [7, 6, 7], 1), 2)

    def test_fixed_slots_are_exact_for_every_budget_with_earliest_ties(self):
        self.assertEqual(spare.PRIMARY, (7, 17, 18, 22, 25))
        slots = tuple(t for t in range(6, 26) if t not in spare.PRIMARY)
        self.assertEqual(spare.OPTIONAL, slots)
        missed = [
            (6, 7),
            (8, 10),
            (9, 11),
            (10, 15),
            (15, 17),
            (15, 17),
            (19, 22),
            (23, 24),
        ]
        covered = [(6, 8), (7, 11), (9, 18), (18, 19), (21, 23), (24, 26)]
        samples = [sample((0, a, b, 95)) for a, b in missed + covered]
        samples.append(sample((0, 5, 7, 95)))  # already affordable at registration
        model = spare.train(iter(samples))
        self.assertEqual(model, json.loads(json.dumps(model, allow_nan=False)))
        self.assertEqual(model, spare.train(reversed(samples)))
        for budget in range(16):
            count, times = brute(missed, slots, budget)
            self.assertEqual(spare.fixed(model, budget), times)
            self.assertEqual(spare.oracle(missed, slots, budget), count)

    def test_unreachable_slots_bound_even_unlimited_activation_credit(self):
        self.assertEqual(spare.oracle([(6, 7), (8, 17), (9, 12)], (6, 16), 15), 2)
        self.assertEqual(spare.oracle([(8, 17)], (7, 17), 2), 0)
        self.assertEqual(spare.oracle([], (), 0), 0)
        for intervals, ticks, budget in (
            ([(8, 8)], (), 1),
            ([(9, 8)], (), 1),
            ([], (), True),
            ([], (True,), 1),
            ([], (), -1),
        ):
            with self.assertRaises(ValueError):
                spare.oracle(intervals, ticks, budget)


class CausalChoices(unittest.TestCase):
    def test_smoothed_rates_use_exact_discount_edges_and_next_primary(self):
        # At 8 three of six end by 17, one ending at the exact primary tick.
        model = spare.train(
            [
                sample(
                    (0, 8, 17, 100),
                    (1, 8, 18, 96),
                    (2, 8, 9, 95),
                    (3, 8, 16, 91),
                    (4, 8, 18, 90),
                    (5, 8, 26, 89),
                )
            ]
        )
        self.assertEqual(model["risks"][spare.OPTIONAL.index(8)], [0.5, 0.6, 0.4])
        self.assertEqual(model["risks"][spare.OPTIONAL.index(6)], [0.5] * 3)
        self.assertEqual(spare.fixed(model, 1), (8,))

    def test_save_one_credit_for_larger_cluster_but_spend_a_second(self):
        rows, caps = sample((0, 6, 7, 100), *((i, 24, 25, 99) for i in range(3)))
        model = spare.train([(rows, caps)])
        self.assertAlmostEqual(model["risks"][0][0], 19 / 27)
        self.assertAlmostEqual(model["thresholds"][0][1], 3 * 47 / 55)
        self.assertEqual(model["thresholds"][0][2], 0)
        self.assertFalse(spare.choose(model, 6, 1, rows[5], caps, (0,)))
        self.assertTrue(spare.choose(model, 6, 2, rows[5], caps, (0,)))
        self.assertTrue(spare.choose(model, 24, 1, rows[23], caps, (0, 1, 2)))
        self.assertFalse(spare.choose(model, 24, 0, rows[23], caps, (0, 1, 2)))
        self.assertFalse(spare.choose(model, 24, 1, rows[23], caps, ()))
        self.assertFalse(spare.choose(model, 7, 1, rows[5], caps, (0,)))

    def test_quiet_samples_ties_and_no_future_information(self):
        large = sample(*((i, 24, 25, 99) for i in range(3)))
        quiet = sample()
        model = spare.train([large, quiet, quiet, quiet])
        self.assertAlmostEqual(model["thresholds"][0][1], 3 * 47 / 55 / 4)
        self.assertFalse(spare.choose(model, 6, 1, CAPS, CAPS, (0,)))
        self.assertTrue(spare.choose(model, 6, 1, CAPS, CAPS, (0, 1)))
        tied = spare.train([sample((0, 6, 7, 100), (1, 24, 25, 100))])
        self.assertTrue(spare.choose(tied, 6, 1, CAPS, CAPS, (0,)))
        self.assertEqual(spare.fixed(tied, 1), (6,))
        saved = json.dumps(model)

        def decisions(block):
            rows, caps = block
            left = 1
            result = []
            for t in spare.OPTIONAL:
                hits = tuple(
                    i for i in range(10) if rows[t - 2][i] > caps[i] >= rows[t - 1][i]
                )
                if spare.choose(model, t, left, rows[t - 1], caps, hits):
                    result.append(t)
                    left -= 1
            return result

        # Identical tick 6 and different futures. The early singleton can
        # be missed entirely by a policy reserving its only activation.
        self.assertEqual(decisions(sample((0, 6, 7, 100))), [])
        self.assertEqual(decisions(sample((0, 6, 17, 100), (1, 24, 25, 95))), [24])
        self.assertEqual(json.dumps(model), saved)

    def test_reject_bad_samples_budgets_or_crossings(self):
        rows, caps = sample()
        for bad in (
            [],
            [(rows[:-1], caps)],
            [(rows, caps[:-1])],
            [(rows, (True,) * 10)],
            [(((0,) * 10,) + rows[1:], caps)],
        ):
            with self.assertRaises(ValueError):
                spare.train(bad)
        model = spare.train([(rows, caps)])
        for n in (True, -1, 16):
            with self.assertRaises(ValueError):
                spare.fixed(model, n)
        for t, left, prices, hits in (
            (5, 1, CAPS, ()),
            (6, -1, CAPS, (0,)),
            (6, True, CAPS, (0,)),
            (6, 1, CAPS, (10,)),
            (6, 1, CAPS, (True,)),
            (6, 1, CAPS, (0, 0)),
            (6, 1, rows[0], (0,)),
        ):
            with self.assertRaises(ValueError):
                spare.choose(model, t, left, prices, caps, hits)
