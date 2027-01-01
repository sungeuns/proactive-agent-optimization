"""Independent history and suffix checks for the bounded price witness replay."""

import unittest
from itertools import product
from unittest.mock import patch

from optional import lantern_latch_pulse_peaks_field as field


def observe(row, limit):
    state = field.Peaks(limit)
    for t, amount in enumerate(row):
        state.push(amount, t)
    return state


class PeaksField(unittest.TestCase):
    def test_all_caps_anchors_and_suffixes_on_short_paths(self):
        # An independent maximum over every suffix defines the unbounded result.
        for row in product((1, 2, 3), repeat=6):
            expected = [
                (x, t) for t, x in enumerate(row) if x > max(row[t + 1 :], default=0)
            ]
            methods = [observe(row, n) for n in (1, 2, 3, None)]
            for method in methods:
                limit = method.limit or len(row)
                # A later rise can free space, but cannot restore a clipped pair.
                cut = -1
                for end in range(1, len(row) + 1):
                    times = [
                        t
                        for t in range(end)
                        if row[t] > max(row[t + 1 : end], default=0)
                    ]
                    if len(times) > limit:
                        cut = max(cut, times[-limit - 1])
                self.assertEqual(method.cut, cut)
                self.assertEqual(method.pairs, [p for p in expected if p[1] > cut])
            for cap, anchor in product(range(5), range(len(row))):
                targets = [
                    t for t in range(anchor + 1, len(row)) if row[t - 1] > cap >= row[t]
                ]
                actual = targets[-1] if targets and row[-1] <= cap else None
                known = False
                for stack in methods:
                    answer = stack.query(cap, anchor)
                    if answer == field.UNKNOWN:
                        self.assertFalse(known)
                        self.assertGreaterEqual(stack.cut, anchor)
                    else:
                        self.assertEqual(answer, actual)
                        known = True
                self.assertTrue(known)

    def test_kept_witness_after_overflow_and_equal_price(self):
        stack = observe([10, 9, 9, 8, 7], 3)
        self.assertEqual(stack.pairs, [(9, 2), (8, 3), (7, 4)])
        self.assertEqual(stack.query(8, 0), 3)
        self.assertEqual(stack.query(9, 0), field.UNKNOWN)
        self.assertIsNone(stack.query(9, 1))
        self.assertIsNone(stack.query(6, 0))

    def test_finite_capacity_has_a_descending_counterexample(self):
        for size in (1, 2, 4, 8, 32):
            row = list(range(size + 1, 0, -1))
            self.assertEqual(observe(row, size).query(size, 0), field.UNKNOWN)
            self.assertEqual(observe(row, None).query(size, 0), 1)

    def test_busy_catalog_can_lose_a_quiet_item(self):
        stable = [100] * field.ANCHOR + [95, 100] + [95] * 39
        busy = [100] * field.ANCHOR + [100, 101] * 20 + [100]
        result = field.empty()
        field.add(result, [stable, busy], 40)
        self.assertEqual(result["reentries"], 1)
        for method in ("changes", "changes_tail"):
            self.assertEqual(result["catalog"][method]["reentries_missed"], 1)
        self.assertEqual(result["catalog"]["unlimited"]["exact_start"], 1)
        self.assertEqual(result["peaks"]["2"]["exact_start"], 1)
        self.assertEqual(result["peaks"]["2"]["reentries_missed"], 0)

    def test_pair_peaks_are_simultaneous(self):
        prefix = [100] * (field.ANCHOR + 1)
        result = field.empty()
        field.add(result, [prefix + [90, 80, 100, 100], prefix + [100, 100, 90, 80]], 4)
        stats = result["peaks"]["unlimited"]
        self.assertEqual(stats["peak_group_pairs"], 4)
        self.assertEqual(stats["peak_item_pairs"], 3)
        self.assertEqual(stats["return_pairs"], 4)

    def test_pinned_results_check_independent_baseline(self):
        doc = field.read()
        row = doc["panels"]["pricecatcher"]["widths"]["10"]["60"]
        self.assertEqual(row["catalog"]["changes_tail"]["reentries_missed"], 46)
        self.assertEqual(row["peaks"]["8"]["reentries_missed"], 2)
        row["catalog"]["changes_tail"]["reentries_missed"] -= 1
        with self.assertRaises(ValueError):
            field.validate(doc)

    def test_reject_modified_plan_and_report(self):
        with patch.object(field, "PIN", "0" * 64), self.assertRaises(ValueError):
            field.read()
        with patch.object(field, "PLAN_SHA", "0" * 64), self.assertRaises(ValueError):
            field.read()
