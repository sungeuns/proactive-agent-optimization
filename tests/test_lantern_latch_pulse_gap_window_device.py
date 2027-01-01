"""Conservative sampled-exposure bounds independent of notification requests."""

import unittest
from copy import deepcopy
from unittest.mock import patch

from optional import lantern_latch_pulse_gap_window_device as lab


class Exposure(unittest.TestCase):
    def test_actual_sample_bounds_must_clear_exclusive_cutoff(self):
        start = [10, 20, "e"]
        self.assertEqual(lab.classify([[0, 5, "b"]], 100), "unknown")
        self.assertEqual(lab.classify([start], 100), "unknown")
        self.assertEqual(lab.classify([start, [94, 99, "b"]], 100), "clear")
        self.assertEqual(lab.classify([start, [94, 100, "b"]], 100), "unknown")
        self.assertEqual(lab.classify([start, [99, 110, "e"]], 100), "unknown")
        self.assertEqual(lab.classify([start, [100, 110, "e"]], 100), "over")
        self.assertEqual(
            lab.classify([start, [21, 24, "b"], [120, 130, "e"]], 100), "over"
        )
        self.assertEqual(
            lab.classify([start, [21, 24, "b"], [90, 120, "u"]], 100), "unknown"
        )

    def test_request_is_not_a_timer_guarantee(self):
        data = {
            "case": "normal",
            "requested": 570,
            "ack": 1000,
            "resume": None,
            "frames": [
                [1000, 1200, "e"],
                [569000, 569900, "e"],
                [581000, 581500, "b"],
                [1170000, 1170300, "b"],
            ],
            "cleanup": False,
        }
        graded = lab.analyze(data)
        self.assertEqual((graded["nominal"], graded["ahead200"]), ("clear", "over"))
        data["cleanup"] = True
        data["frames"][-1][-1] = "e"
        graded = lab.analyze(data)
        self.assertEqual(graded["nominal"], "over")
        self.assertTrue(graded["censored"])
        self.assertEqual(graded["over_us"], 469000)


class Recorded(unittest.TestCase):
    def test_verification_never_launches_desktop(self):
        with patch.object(lab.subprocess, "run", side_effect=AssertionError):
            doc = lab.read()
        self.assertEqual(len(lab.totals(doc)), 24)
        self.assertFalse(doc["live_desktop"])
        self.assertFalse(doc["sent"])
        for entry in lab.totals(doc):
            self.assertIn(entry["requested"], (570, 3500))
            if entry["nominal"] == "over":
                self.assertEqual(entry["ahead200"], "over")

    def test_reject_wrong_clock_labels_missing_runs_and_altered_source(self):
        original = lab.read()
        for change in (
            "backwards",
            "ack",
            "value",
            "cut",
            "case",
            "source",
            "template",
            "desktop",
        ):
            data = deepcopy(original)
            row = data["lanes"]["dunst"]["rows"][0]
            if change == "backwards":
                row["frames"][1][0] = 0
            elif change == "ack":
                row["ack"] = row["frames"][0][0] + 1
            elif change == "value":
                row["frames"][0][2] = "bad"
            elif change == "cut":
                row["frames"].pop()
            elif change == "case":
                data["lanes"]["tk"]["rows"].pop()
            elif change == "source":
                data["sources"]["worker"] = "0" * 64
            elif change == "template":
                data["lanes"]["override"]["templates"]["exact"] = "0" * 64
            elif change == "desktop":
                data["live_desktop"] = True
            with self.subTest(change=change), self.assertRaises(ValueError):
                lab.check(data)

    def test_forced_faults_and_normal_cases_remain_distinct(self):
        records = lab.totals(lab.read())
        self.assertEqual(sum(r["samples"] for r in records), 5962)
        self.assertEqual(sum(r["unknown_samples"] for r in records), 0)
        self.assertEqual({r["ahead200"] for r in records}, {"over"})
        for kind in ("normal", "owned"):
            rows = [r for r in records if r["case"] == kind]
            self.assertEqual(len(rows), 6)
            self.assertEqual({r["nominal"] for r in rows}, {"clear"})
            for r in rows:
                self.assertLess(r["next_blank_us"], (r["requested"] + 131) * 1000)
                self.assertFalse(r["censored"])
        for case, low, high in (
            ("queue", 118396, 121913),
            ("override", 470499, 475382),
            ("stall", 213947, 218096),
        ):
            rows = [r for r in records if r["case"] == case]
            self.assertEqual(
                sorted(r["requested"] for r in rows), [570, 570, 3500, 3500]
            )
            self.assertEqual({r["nominal"] for r in rows}, {"over"})
            self.assertEqual({r["censored"] for r in rows}, {case == "override"})
            self.assertEqual(
                {r["next_blank_us"] is None for r in rows}, {case == "override"}
            )
            durations = [r["over_us"] for r in rows]
            self.assertEqual((min(durations), max(durations)), (low, high))
