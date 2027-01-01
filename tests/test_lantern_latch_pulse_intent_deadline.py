"""Check per-item timing limits against the pinned WooCommerce screen trials."""

import unittest

from optional import lantern_latch_pulse_intent_deadline as deadline


class DeadlineSensitivityTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.results = deadline.report()

    def test_exact_deadline_fails_both_checks(self):
        self.assertEqual(self.results["waits_s"], (0, 1, 3, 5, 10, 15, 30))
        self.assertEqual(self.results["reserve_ms"], 700)
        # One disappearance hits the cutoff, another leaves 1 ms but the
        # notification has exactly 700 ms left. Only the third passes both.
        windows = [
            deadline.window(5000, 4000, 3200),
            deadline.window(5000, 3999, 3300),
            deadline.window(5000, 3999, 3299),
        ]
        summary = deadline.summarize(
            {"single": 3, "eligible": 4, "missed": 1, "unknown_frames": 0}, windows
        )
        self.assertEqual(summary["clearance"]["on_time"][:3], [3, 2, 0])
        self.assertEqual(summary["with_reserve"]["on_time"][:3], [3, 1, 0])

    def test_screen_only_counts_successful_products(self):
        for arm, row in self.results["screen"].items():
            with self.subTest(arm=arm):
                success = 8 if arm in ("current_html", "current_json") else 13
                self.assertEqual(row["eligible"], 13)
                self.assertEqual(row["observed"], success)
                self.assertEqual(row["missed"], 13 - success)
                for metric in ("clearance", "with_reserve"):
                    self.assertEqual(row[metric]["on_time"], [success] * 3 + [0] * 4)
        hybrid = self.results["screen"]["hybrid"]
        clearance = hybrid["clearance"]["window_ms"]
        guarded = hybrid["with_reserve"]["window_ms"]
        self.assertEqual((min(clearance), max(clearance)), (3419, 3728))
        self.assertEqual((min(guarded), max(guarded)), (3303, 3604))

    def test_relay_keeps_expired_items_and_uses_individual_deadlines(self):
        first, repeat = self.results["relay"], self.results["relay_repeat"]
        for row in (first, repeat):
            self.assertEqual(row["eligible"], 8)
            self.assertEqual(row["observed"], 6)
            self.assertEqual(row["missed"], 2)
            self.assertEqual(row["clearance"]["on_time"], [6, 6, 5, 5, 4, 4, 0])
        self.assertEqual(first["unknown_frames"], 1)
        self.assertEqual(repeat["unknown_frames"], 0)
        self.assertEqual(first["with_reserve"]["on_time"], [6, 6, 5, 4, 4, 4, 0])
        self.assertEqual(repeat["with_reserve"]["on_time"], [6, 6, 5, 5, 4, 4, 0])
        self.assertEqual(first["clearance"]["window_ms"][1], 5040)
        self.assertEqual(first["with_reserve"]["window_ms"][1], 4923)
