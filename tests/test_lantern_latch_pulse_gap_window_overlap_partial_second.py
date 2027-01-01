"""The fixed, empty period and the diagnostic must not be conflated."""

import unittest
from copy import deepcopy

from optional import lantern_latch_pulse_gap_window_overlap_partial_second as audit


class Replication(unittest.TestCase):
    def test_zero_denominator_is_kept(self):
        doc = audit.read()
        self.assertEqual(
            doc["coverage"],
            {"at_end": 7707, "maximum": 383, "sufficient": 0, "blank_hours": 287},
        )
        fixed = doc["locked"]
        self.assertEqual(fixed["enrollment"]["totals"]["target"], 0)
        self.assertEqual(fixed["verified"], 0)
        extra = doc["anchor_only"]
        self.assertEqual(extra["verified"], 640)
        self.assertEqual(extra["enrollment"]["totals"]["target"], 390)
        pair = extra["enrollment"]["windows"]["8"]["catalog"]
        self.assertEqual(
            [pair[arm]["found"] for arm in ("opening", "waiting")], [279, 296]
        )

    def test_separate_cohorts_and_measured_caps(self):
        doc = audit.read()
        for changes in (
            ("coverage", "maximum", 504),
            ("anchor_only", "verified", 639),
            ("locked", "enrollment", doc["anchor_only"]["enrollment"]),
        ):
            altered = deepcopy(doc)
            outer, key, value = changes
            altered[outer][key] = value
            with self.assertRaises(ValueError):
                audit.check(altered)

    def test_two_census_rules_share_one_window(self):
        source = audit.run.unit()
        self.assertIn(b"16664*24-1", source)
        self.assertIn(b"i<16;", source)
        self.assertIn(b"Retail panel(false), diagnostic(true);", source)
        self.assertIn(b"if(!relaxed && (!p[TRAIN] || count<TRAIN*3/4))", source)
