"""Check repeat-offer summaries against independent completions and simple cases."""

import unittest
from copy import deepcopy
from itertools import product
from math import inf

from optional import catch_renew_encore_gap as g
from optional import catch_renew_encore_gap_guard as guard


class RepeatEvidence(unittest.TestCase):
    def test_all_completions(self):
        # Every missing slot may take any of these known values.
        for rows in product((None, -4, 1, 2, 4), repeat=4):
            outcomes = list(
                product(*[(p,) if p is not None else (-4, 1, 2, 4) for p in rows])
            )
            for k in (1, 2, 3):
                lo = g.peaks(rows, k, 1)
                hi = g.peaks(rows, k, 1, inf)
                for start in range(len(rows) + 1):
                    scores = [
                        max(
                            (
                                min(path[i : i + k])
                                for i in range(start, len(path) - k + 1)
                            ),
                            default=0,
                        )
                        for path in outcomes
                    ]
                    for limit in (1, 2, 3):
                        self.assertEqual(g.above(lo, start, limit), min(scores) > limit)
                        self.assertEqual(g.above(hi, start, limit), max(scores) > limit)

    def test_latest_and_strongest_can_both_fail(self):
        rows = (4, 4, 1, 3, 3, 1, 2, 2)
        evidence = g.peaks(rows, 2, 1)
        self.assertEqual(evidence, [(7, 2), (4, 3), (1, 4)])
        self.assertFalse(g.above(evidence[:1], 3, 2))
        self.assertFalse(g.above(evidence[-1:], 3, 2))
        self.assertTrue(g.above(evidence, 3, 2))
        self.assertFalse(g.above(evidence, 4, 2))
        self.assertEqual(g.peaks((2, 2, 2), 2, 1), [(2, 2)])

    def test_missing_is_not_stockout(self):
        for middle in (None, -10, 1):
            history = (2, middle, 2)
            self.assertFalse(g.above(g.peaks(history, 2, 1), 0, 1))
            self.assertEqual(g.above(g.peaks(history, 2, 1, inf), 0, 1), middle is None)
        with self.assertRaises(ValueError):
            g.peaks((), 0, 1)

    def test_single_false_edit_and_single_real_spike(self):
        blank = (g.LOW,) * 3
        self.assertFalse(any(g.full(x, g.LOW) for x in g.false_claims(blank, 1)))
        self.assertTrue(any(g.full(x, g.LOW) for x in g.false_claims(blank, 2)))
        self.assertTrue(
            any(g.full(x, g.LOW) for x in g.false_claims(blank + (g.HIGH,), 1))
        )

    def test_frozen_evidence(self):
        doc = g.verified()
        self.assertEqual(sum(d["stats"]["cases"] for d in doc["lost"].values()), 211968)
        copied = deepcopy(doc)
        copied["lost"]["0"]["methods"]["public_pairs"]["fp"] += 1
        with self.assertRaises(ValueError):
            g.validate(copied)

    def test_disjoint_is_stronger_than_three(self):
        triple = (4, 4, 4)
        split = (4, 4, 1, 4, 4)
        self.assertFalse(guard.survives(triple, 1, 2))
        self.assertFalse(guard.evidence(triple, 1, 1))
        self.assertTrue(guard.survives(split, 1, 2))
        self.assertEqual(guard.evidence(split, 1, 1), [(1, 4)])
        self.assertFalse(guard.survives(split, 2, 2))
        self.assertFalse(guard.evidence(split, 2, 1))
        with self.assertRaises(ValueError):
            guard.evidence((4,) * 7, 2, 1)

    def test_disjoint_replay(self):
        stats = guard.verified()["counts"]
        self.assertEqual(stats["flip_1_protect_one"], 0)
        self.assertEqual(stats["flip_2_protect_two"], 0)
        self.assertGreater(stats["flip_2_protect_one"], 0)
        self.assertGreater(stats["protect_one"], stats["four"])
