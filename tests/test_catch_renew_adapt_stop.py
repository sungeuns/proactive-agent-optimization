"""Verify stop behavior with two isolated subscription groups and paid updates."""

import unittest

from optional import catch_renew_adapt_stop as s


def item(i, price):
    day = 1 if i < 4 else 4
    return s.a.Booking(
        i, day - 1, day, day + 1, i % 4, False, True, -1, -1, -1, price, ()
    )


class StopTests(unittest.TestCase):
    def setUp(self):
        self.rows = [item(i, -8) for i in range(8)]
        self.order = {1: [0, 1, 2, 3], 4: [4, 5, 6, 7]}
        # Register 0 is the sole claimed unsupported SKU at t=1.
        # Then 5 has an unsupported announcement, while training favored 6.
        self.env = {
            "learn": [3, 1, 3, 3, 3, 3, 1, 3],
            "known": [0, 4, 4, 4, 4, 0, 4, 4],
            "actual": [4] * 8,
        }

    def choices(self, mode):
        picks, skips, trigger = s.guarded(
            self.rows, self.order, self.env, False, mode, 0
        )
        return [i for i in range(8) if picks & (1 << (8 * i))], skips, trigger

    def test_shop_block_applies_only_on_later_dates(self):
        self.assertEqual(self.choices("shop"), ([0, 6], 4, 1))
        self.assertEqual(self.choices("bucket"), ([0, 5], 1, 1))
        self.assertEqual(self.choices("vintage"), ([0, 5], 0, 1))
        self.rows[5] = self.rows[5]._replace(joined=1)
        self.assertEqual(self.choices("vintage"), ([0, 6], 1, 1))

    def test_unseen_or_absent_response_cannot_trigger(self):
        self.rows[0] = item(0, 0)
        self.env["actual"][1] = 0
        self.env["actual"][5] = 0
        for mode in s.MODES:
            self.assertEqual(self.choices(mode), ([0, 5], 0, 0))

    def test_no_mismatch_matches_unblocked_control(self):
        self.env["actual"] = self.env["known"].copy()
        expected = s.b.ranked(self.rows, self.order, self.env, "retain", 0)[0]
        for mode in s.MODES:
            self.assertEqual(
                s.guarded(self.rows, self.order, self.env, False, mode, 0),
                (expected, 0, 0),
            )

    def test_archive(self):
        doc = s.verify()
        stable = doc["scenarios"]["stable"]
        self.assertEqual(stable["wrong"]["shop"]["plus"], 23893)
        self.assertEqual(stable["wrong"]["shop"]["minus"], 0)
        stable["retain"]["bucket"]["triggered"] = 1
        with self.assertRaises(ValueError):
            s.validate(doc)
