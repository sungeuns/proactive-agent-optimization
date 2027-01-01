"""Keep main and secondary denominators distinct. Check the on-device opt-in path."""

import unittest
from copy import deepcopy

from optional import lantern_latch_pulse_gap_window_overlap_partial_join as audit
from optional import lantern_latch_pulse_gap_window_overlap_partial_wait as replay


class Enrollment(unittest.TestCase):
    def test_frozen_results(self):
        doc = audit.read()
        self.assertEqual(doc["totals"]["target"], 302)
        for k, label, early, late in (
            ("2", "catalog", 11, 59),
            ("2", "continuous", 59, 244),
            ("8", "catalog", 7, 123),
            ("8", "continuous", 33, 157),
        ):
            arms = doc["windows"][k][label]
            self.assertEqual(
                (arms["opening"]["found"], arms["waiting"]["found"]), (early, late)
            )

    def test_reject_inconsistent_totals_and_tampering(self):
        doc = audit.read()
        for key in ("found", "late", "enrolled", "additional", "with_found"):
            altered = deepcopy(doc)
            altered["windows"]["2"]["catalog"]["waiting"][key] = 1000000
            with self.assertRaises(ValueError):
                audit.check(altered)

    def test_pilot_suppresses_first_crossing_and_keeps_later_one(self):
        rows = ["--HLHHL".ljust(168, "-"), "---".ljust(168, "-")]
        self.assertEqual(replay.replay(rows, 2, False), (0, 1))
        self.assertEqual(replay.replay(rows, 8, False), (0, 0))
        replay.smoke()
