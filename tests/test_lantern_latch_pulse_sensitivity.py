"""One-based price observations, equal-price runs, and seller exclusion."""

import unittest
from collections import Counter
from itertools import product
from unittest.mock import patch

from optional import lantern_latch_pulse_sensitivity as s


class Sensitivity(unittest.TestCase):
    def test_recent_matches_forward_eight_runs_on_binary_paths(self):
        # The baseline uses the prior zero-based forward implementation.
        for tail in product((95, 100), repeat=10):
            row = [100, 95] * 7 + list(tail)
            state = s.pairs.Recent(8)
            for index, price in enumerate(row):
                state.push(price, index)
            for cap in (94, 95, 100):
                expected = state.query(cap, s.ANCHOR - 1)
                if expected not in (None, s.audit.UNKNOWN):
                    expected += 1
                self.assertEqual(s.recent(row, len(row), cap), expected)

    def test_anchor_inclusive_and_latest_reentry(self):
        prefix = [100] * s.ANCHOR
        for tail, expected in (([95, 95], 16), ([95, 96, 95], 18), ([95, 96], None)):
            row = prefix + tail
            self.assertEqual(s.truth(row, len(row), 95), expected)
            self.assertEqual(s.recent(row, len(row), 95), expected)
        self.assertIsNone(s.truth([100] * 14 + [95] * 4, 18, 95))

    def test_tied_top_gain_removes_fewest_peak_misses(self):
        rows = [
            Counter(starts=8, recent8_missed=6, peaks8_missed=2),
            Counter(starts=7, recent8_missed=5, peaks8_missed=1),
            Counter(starts=2, recent8_missed=1, peaks8_missed=2),
        ]
        result = s.combine(rows)
        self.assertEqual(result, s.combine(rows[::-1]))
        self.assertEqual((result["improved"], result["worse"]), (2, 1))
        self.assertEqual(result["largest_gain"], 4)
        self.assertEqual(result["without_top_recent8_missed"], 7)
        self.assertEqual(result["without_top_peaks8_missed"], 4)

    def test_merge_seller_masks_and_use_explicit_limits(self):
        # The earlier large price is lost from eight consecutive runs.
        path = [100] * 15 + [90, 91] * 33
        groups = {(7, 1): [path], (7, 2): [path], (8, 1): [[1] * 81]}
        with patch.object(s.audit, "Peaks", wraps=s.audit.Peaks) as tracker:
            result = s.analyze(groups)["95"]["60"]
        self.assertEqual(
            [call.args for call in tracker.call_args_list], [(8,), (32,)] * 3
        )
        self.assertEqual(result["watches"], 3)
        self.assertEqual(result["sellers"], 2)
        self.assertEqual(result["zero_cap"], 1)
        self.assertEqual(result["sellers_with_starts"], 1)
        self.assertEqual(result["improved"], 1)
        self.assertEqual(result["largest_gain"], 2)
        self.assertEqual(result["without_top_recent8_missed"], 0)

    def test_offline_packet_and_seller_exclusion(self):
        doc = s.read()
        row = doc["cases"]["95"]["60"]
        self.assertEqual((row["recent8_missed"], row["peaks8_missed"]), (435, 4))
        self.assertEqual((row["improved"], row["sellers"]), (298, 1054))
        row["largest_gain"] += 1
        with self.assertRaises(ValueError):
            s.validate(doc)

    def test_reject_changed_pins(self):
        with patch.object(s, "PIN", "0" * 64), self.assertRaises(ValueError):
            s.read()
        with patch.object(s, "PLAN_SHA", "0" * 64), self.assertRaises(ValueError):
            s.read()
