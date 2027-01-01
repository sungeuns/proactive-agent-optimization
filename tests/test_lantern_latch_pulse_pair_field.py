"""Same-cap controls for last price runs and strict suffix maxima."""

import unittest
from itertools import product
from unittest.mock import patch

from optional import lantern_latch_pulse_pair_field as field


def collect(method, row, k):
    state = method(k)
    for t, price in enumerate(row):
        state.push(price, t)
    return state


class PairField(unittest.TestCase):
    def test_all_run_tails_and_queries_on_short_paths(self):
        for row in product((1, 2, 3), repeat=6):
            runs = [
                (price, t)
                for t, price in enumerate(row)
                if t + 1 == len(row) or row[t + 1] != price
            ]
            for k in (2, 3, 4, None):
                state = collect(field.Recent, row, k)
                stack = collect(field.peaks.Peaks, row, k)
                n = k or len(row)
                self.assertEqual(state.pairs, runs[-n:])
                self.assertEqual(state.cut, runs[-n - 1][1] if len(runs) > n else -1)
                for cap, anchor in product(range(5), range(len(row))):
                    crossings = [
                        t
                        for t in range(anchor + 1, len(row))
                        if row[t - 1] > cap >= row[t]
                    ]
                    latest = crossings[-1] if crossings and row[-1] <= cap else None
                    answer = state.query(cap, anchor)
                    if answer == field.peaks.UNKNOWN:
                        self.assertGreaterEqual(state.cut, anchor)
                        self.assertLessEqual(row[-1], cap)
                        self.assertFalse(any(price > cap for price, _ in state.pairs))
                    else:
                        self.assertEqual(answer, latest)
                        self.assertEqual(stack.query(cap, anchor), latest)

    def test_equal_runs_use_last_observation_and_cut(self):
        state = collect(field.Recent, [120] * 3 + [100] * 10 + [97] * 2, 2)
        self.assertEqual(state.query(97, 10), 13)
        self.assertEqual(state.query(100, 2), field.peaks.UNKNOWN)
        self.assertIsNone(state.query(100, 3))
        self.assertEqual(field.size(state), len(b"[2,[[100,12],[97,14]]]"))
        uncut = collect(field.Recent, [97, 97], 2)
        self.assertEqual(field.size(uncut), len(b"[-1,[[97,1]]]"))

    def test_reentry_vs_first_entry_and_no_entry(self):
        result = field.empty()
        prefix = [100] * field.ANCHOR
        # The middle four prices change without crossing 95 again. In the
        # final path there is no new crossing even though recent is unsure.
        block = [
            prefix + [95, 100, 94, 90, 94, 90],
            prefix + [100, 100, 94, 90, 94, 90],
            prefix + [95, 91, 94, 90, 94, 90],
        ]
        field.add(result, block, 5)
        self.assertEqual(result["snapshot_found"], 1)
        self.assertEqual(result["current_starts"], 2)
        self.assertEqual(result["reentries"], 1)
        stats = result["limits"]["4"]
        self.assertEqual(stats["recent"]["unknown"], 3)
        self.assertEqual(stats["recent"]["unknown_start"], 2)
        self.assertEqual(stats["recent"]["reentries_missed"], 1)
        self.assertEqual(stats["peaks"]["reentries_missed"], 0)
        self.assertEqual(stats["peaks_only"], 2)
        self.assertEqual(stats["recent_only"], 0)
        self.assertEqual(result["limits"]["unlimited"]["both"], 2)

    def test_descending_paths_can_exhaust_either_summary(self):
        for k, method in product((2, 4, 8, 32), (field.Recent, field.peaks.Peaks)):
            row = list(range(k + 1, 0, -1))
            self.assertEqual(collect(method, row, k).query(k, 0), field.peaks.UNKNOWN)
            self.assertEqual(collect(method, row, None).query(k, 0), 1)

    def test_pinned_equal_budget_results(self):
        doc = field.read()
        row = doc["panels"]["pricecatcher"]["widths"]["10"]["60"]
        stats = row["limits"]["8"]
        self.assertEqual([stats[key] for key in field.PAIRED], [1411, 0, 152, 3])
        self.assertEqual(stats["recent"]["return_bytes"], 526926)
        self.assertEqual(stats["peaks"]["return_bytes"], 221293)
        self.assertEqual(stats["recent"]["reentries_missed"], 88)
        self.assertEqual(stats["peaks"]["reentries_missed"], 2)
        tied = doc["panels"]["appliances"]["widths"]["10"]["240"]["limits"]["8"]
        self.assertEqual(tied["both"], 5)
        self.assertEqual(tied["peaks_only"], 0)

    def test_reject_inconsistent_counts_and_modified_inputs(self):
        for key in ("unknown_start", "false_start", "false_absence", "exact_start"):
            doc = field.read()
            stats = doc["panels"]["pricecatcher"]["widths"]["10"]["60"]["limits"]["8"]
            stats["recent"][key] += 1
            with self.assertRaises(ValueError):
                field.validate(doc)
        for attr in ("PLAN_SHA", "PIN"):
            with patch.object(field, attr, "0" * 64), self.assertRaises(ValueError):
                field.read()
