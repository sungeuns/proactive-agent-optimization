"""Forward capacity choices from early exports only."""

import unittest
from unittest.mock import patch

from optional import lantern_latch_pulse_pool_forward as f


class Forward(unittest.TestCase):
    def test_peak_and_rounding_boundaries(self):
        for n, expected in ((2, (2, 4)), (3, (4, 8)), (5, (8, 32)), (9, (32, 32))):
            row = list(range(n, 0, -1))
            self.assertEqual(f.choose([row]), expected)
        # Earlier peak is 5 across two products, even though the end needs 2.
        self.assertEqual(f.choose([[9, 8, 7, 6, 10], [9, 9, 9, 9, 9]]), (4, 8))
        self.assertEqual(f.choose([[9, 8, 7], [9, 9, 9]]), (2, 4))

    def test_identical_calibration_divergent_followup(self):
        reports = []
        for tail in ([95, 94, 93], [95, 95, 95]):
            row = f.blank()
            f.add(row, [[100, 100, *tail]], 2)
            reports.append(row)
        first, last = reports
        for arm in ("chosen", "extra"):
            self.assertEqual(first[arm]["slots"], last[arm]["slots"])
            self.assertEqual(first[arm]["early_cut"], 0)
        self.assertEqual(first["chosen"]["later_cut"], 1)
        self.assertEqual(first["chosen"]["missed"], 1)
        self.assertEqual(first["extra"]["exact"], 1)
        self.assertEqual(last["chosen"]["later_cut"], 0)
        self.assertEqual(last["chosen"]["exact"], 1)

    def test_initial_cut_need_not_imply_later_cut_or_miss(self):
        result = f.run([[100, 99, 98, 97, 96, 105, 91]], 5, "shared", 4)
        self.assertEqual(result["early_cut"], 1)
        self.assertEqual(result["later_cut"], 0)
        self.assertEqual(result["exact"], 1)
        self.assertEqual(result["missed"], 0)

    def test_no_archive_needed_and_control_drift_fails(self):
        with patch.object(f.field, "groups", side_effect=AssertionError):
            doc = f.read()
            row = doc["panels"]["feb"]["results"]
            self.assertEqual(row["shared4"]["missed"], 1)
            row["shared4"]["bytes"] += 1
            with self.assertRaises(ValueError):
                f.check(doc)
