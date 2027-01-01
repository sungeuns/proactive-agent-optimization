"""Recompute time feasibility from inclusive windows, independently of the plugin."""

import json
import unittest

from optional.woo.overlap import REPORT, RETRIES, compare, run
from optional.woo.preflight import REPORT as PREFLIGHT


class Overlap(unittest.TestCase):
    def test_exhaustive_small_windows(self):
        for end in range(1, 9):
            plan = set(range(end + 1))
            for first in range(-10, 12):
                for last in range(first + 1, 16):
                    actual = set(range(first, last + 1))
                    observation = compare(end, first, last - end)
                    self.assertEqual(
                        observation["overlapping_seconds"], len(plan & actual)
                    )
                    self.assertEqual(observation["any_overlap"], bool(plan & actual))
                    self.assertEqual(observation["planned_start_hit"], 0 in actual)
                    self.assertEqual(
                        observation["duration_detected"], len(plan) != len(actual)
                    )
                    self.assertEqual(
                        observation["both_checked_detected"], plan != actual
                    )

    def test_retries_at_inclusive_edges(self):
        for retry in RETRIES:
            column = f"start_or_{retry}s"
            self.assertEqual(compare(retry, retry, 1)[column], 1)
            self.assertEqual(compare(retry, retry + 1, 2)[column], 0)
            self.assertEqual(compare(retry - 1, retry, 2)[column], 0)
            self.assertEqual(compare(retry, 1, -1)[column], 0)
        with self.assertRaises(ValueError):
            compare(10, 10, 0)

    def test_published_replay(self):
        data = json.loads(REPORT.read_bytes())
        actual = json.loads(PREFLIGHT.read_bytes())
        self.assertEqual(run(), data)
        self.assertEqual(data["cases"], 500)
        totals = data["total"]
        self.assertEqual(
            totals["both_checked_detected"], actual["summary"]["correctly_flagged"]
        )
        self.assertEqual(totals["duration_detected"], 200)
        self.assertEqual(totals["planned_start_hit"], 324)
        self.assertEqual(totals["any_overlap"], 479)
        self.assertEqual(
            [totals[f"start_or_{s}s"] for s in RETRIES], [324, 324, 354, 479, 479]
        )
