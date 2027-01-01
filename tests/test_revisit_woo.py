"""No shopping requests in CI. Replay the isolated WooCommerce evidence."""

import json
import unittest

from optional.revisit_woo import PHASES, REPORT, grade


class RevisitWoo(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(REPORT.read_bytes())
        self.result = grade(self.data)

    def test_rearm_requires_a_new_threshold_crossing(self):
        d = self.result["clean"]
        self.assertEqual(len(d["direct"]["lookups"]), 30)
        self.assertEqual(len(d["direct_once"]["exact"]), 4)
        self.assertEqual(d["current_exact"]["exact"], d["direct"]["exact"])
        self.assertEqual(len(d["current_exact"]["lookups"]), 7)
        self.assertIn("before_again/14", d["direct"]["exact"])

    def test_stale_and_delayed_candidates(self):
        d = self.result["clean"]
        self.assertEqual(len(d["stale"]["extra_or_stale"]), 5)
        self.assertEqual(d["stale_exact"]["alerts"], {})
        delayed = self.result["delayed"]
        self.assertEqual(len(delayed), 5)
        self.assertEqual(sum(v > 100000 for _, v in delayed.values()), 3)
        self.assertTrue(all(u != v for u, v in delayed.values()))

    def test_missing_row_does_not_restore_revoked_consent(self):
        limited = self.result["limited"]
        self.assertEqual(limited["current_exact"]["missed"], ["shipping/13"])
        self.assertEqual(limited["fallback_exact"]["exact"], limited["direct"]["exact"])
        self.assertEqual(len(limited["fallback_exact"]["lookups"]), 11)
        for scenario in limited.values():
            self.assertNotIn("sale_again/10", scenario["lookups"])
            self.assertNotIn("shipping_again/10", scenario["lookups"])

    def test_close_keeps_cart_access_but_restores_all_five(self):
        self.assertNotIn("close", PHASES)
        self.assertEqual(
            self.data["after_close"], self.data["phases"]["before"]["copy"]["items"]
        )

    def test_changed_second_cart_is_rejected(self):
        self.data["phases"]["shipping"]["checks"]["10"]["row"]["total"] += 1
        with self.assertRaises(ValueError):
            grade(self.data)
