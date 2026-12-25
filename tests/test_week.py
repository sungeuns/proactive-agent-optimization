import unittest

from experiments.week import run


class WeekTests(unittest.TestCase):
    def test_fanout_recovery_and_expiration(self):
        summary = run()
        self.assertEqual(summary["receipts"], 18)
        self.assertEqual(summary["setup_reads"], 72)
        self.assertEqual(summary["post_restart_callbacks"], 48)
        self.assertEqual(summary["post_restart_offer_reads"], 42)
        self.assertEqual(
            summary["receipts_by_group"],
            {
                "day_1_discount": 6,
                "day_2_restock": 6,
                "day_3_discount": 6,
                "revoked_while_queued": 0,
                "unchanged": 0,
                "discount_at_expiry": 0,
            },
        )
