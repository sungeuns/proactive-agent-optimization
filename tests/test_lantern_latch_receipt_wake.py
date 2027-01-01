"""Independent boundary and coverage checks for receipt wake schedules."""

import unittest
from itertools import product

from optional import lantern_latch_receipt_wake as study


def score(changes, initial=(100, 0)):
    pairs = []
    for d in range(22):
        initial = changes.get(d, initial)
        pairs.append(initial)
    result = study.empty()
    study.record(result, pairs)
    return result["scenarios"]


class Signals(unittest.TestCase):
    def test_no_discounts_still_count_watches_and_signals(self):
        rows = score({1: (110, 0), 2: (100, 0)})["perfect"]
        self.assertEqual(rows["change"]["signals"], 2)
        self.assertEqual(rows["fall"]["visits"], 1)
        self.assertEqual(rows["daily"]["visits"], 21)
        self.assertEqual(rows["weekly"]["visits"], 3)
        self.assertTrue(all(not any(x["lags"]) for x in rows.values()))

    def test_shipping_and_cumulative_decreases(self):
        rows = score({1: (90, 8), 2: (90, 6), 3: (90, 5)}, (90, 10))["perfect"]
        for mode in ("five", "product"):
            self.assertEqual(rows[mode]["missed"], 1)
        self.assertEqual(rows["weekly"]["lags"][4], 1)
        self.assertEqual(rows["fall"]["first"], 1)
        self.assertEqual(rows["fall"]["visits"], 3)
        self.assertEqual(rows["fall_weekly"]["visits"], 6)

    def test_outage_inclusive_weekly_fallback_and_lost_short_episode(self):
        frames = score(
            {
                7: (95, 0),
                8: (94, 0),
                9: (100, 0),
                10: (90, 0),
                11: (100, 0),
                14: (95, 0),
                15: (94, 0),
            }
        )
        valid = frames["perfect"]["fall_weekly"]
        self.assertEqual((valid["overlap"], valid["visits"], valid["first"]), (2, 6, 3))
        self.assertEqual(valid["rescued_weekly"], 1)
        broken = frames["lost_8_14"]
        self.assertEqual(broken["fall"]["lost"], 3)
        self.assertEqual(broken["fall"]["lags"][1], 1)
        self.assertEqual(broken["fall_weekly"]["overlap"], 1)
        self.assertEqual(broken["fall_weekly"]["first"], 2)
        self.assertEqual(broken["fall_weekly"]["missed"], 1)
        self.assertEqual(broken["weekly"], frames["perfect"]["weekly"])

    def test_exhaustive_ties_threshold_and_reentry(self):
        for values in product((94, 95, 96), repeat=5):
            entries = sum(
                x > 95 >= y for x, y in zip((100, *values[:-1]), values, strict=True)
            )
            rows = score({i: (v, 0) for i, v in enumerate(values, 1)})["perfect"]
            self.assertEqual(rows["fall"]["first"], entries)
            self.assertEqual(rows["fall_weekly"]["first"], entries)
            self.assertEqual(rows["weekly"]["missed"], entries - int(values[-1] <= 95))

    def test_followups_and_registrations_in_each_window(self):
        runs = study.read()["runs"]
        for k, drops, fallback_misses in (("1", 3938, 33), ("2", 3373, 57)):
            group = runs[k]
            n = group["registrations"]
            clean = group["scenarios"]["perfect"]
            outage = group["scenarios"]["lost_8_14"]
            self.assertEqual(clean["fall"]["visits"], drops)
            self.assertEqual(clean["fall"]["first"], group["episodes"])
            self.assertGreater(clean["daily"]["visits"] + n, 10 * (drops + n))
            self.assertEqual(outage["fall_weekly"]["missed"], fallback_misses)
            self.assertLess(fallback_misses, outage["fall"]["missed"])

    def test_saved_report_and_tampering(self):
        doc = study.read()
        total = sum(
            x["scenarios"]["perfect"]["weekly"]["missed"] for x in doc["runs"].values()
        )
        self.assertEqual(total, 277)
        doc["runs"]["2"]["scenarios"]["perfect"]["five"]["lags"][2] += 1
        with self.assertRaises(ValueError):
            study.check(doc)
