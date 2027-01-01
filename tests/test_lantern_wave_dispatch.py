"""Dispatch replay over fixed local evidence."""

import sys
import unittest
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from optional import lantern_wave_dispatch as dispatch


class Dispatch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.results = dispatch.analyze(dispatch.wave.load())

    def test_measured_windows(self):
        for g, summary, longest in (
            (1, (229, 4219, 8524), (8464, 60)),
            (10, (76, 831.5, 1952), (1890, 62)),
            (100, (68, 303.5, 611), (516, 95)),
        ):
            result = self.results[g]
            self.assertEqual(result["min_median_max_ms"], summary)
            self.assertEqual(result["longest_before_after_phase_end_ms"], longest)
            self.assertEqual((result["timely"], result["wrong"]), (14, 0))
            self.assertEqual(
                {k: len(v) for k, v in result["gaps_ms_by_k"].items()},
                {0: 0, 1: 1, 6: 6, 7: 7},
            )
        self.assertEqual(
            self.results[100]["gaps_ms_by_k"][7], [69, 460, 383, 307, 230, 155, 549]
        )

    def test_conditional_lower_bounds(self):
        for g, base, counts, totals in (
            (1, 842, (13, 13, 6), (855, 855, 848)),
            (10, 122, (13, 6, 0), (135, 128, 122)),
            (100, 50, (8, 0, 0), (58, 50, 50)),
        ):
            result = self.results[g]
            self.assertEqual(result["http"], base)
            for key, expected in (
                ("hypothetical_extra_get_min", counts),
                ("hypothetical_http_min", totals),
            ):
                self.assertEqual(result[key], dict(zip((250, 1000, 5000), expected)))

    def test_right_at_limit_and_custom_limits(self):
        self.assertEqual(dispatch.exposure([249, 250, 251], 250), 2)
        self.assertEqual(dispatch.exposure([], 1), 0)
        for invalid in (0, -1, True, 0.3):
            with self.assertRaises(ValueError):
                dispatch.exposure([1], invalid)

    def test_reverse_clock_rejected(self):
        arm = dispatch.wave.load()["rows"][1]["arms"]["1"]
        arm["lanes"]["0"]["send"] = arm["finish"] - 1
        with self.assertRaises(RuntimeError):
            list(dispatch.intervals(arm, arm["finish"] + 1))


if __name__ == "__main__":
    unittest.main()
