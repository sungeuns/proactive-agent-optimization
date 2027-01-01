"""Distinguish later price episodes from a repeated snapshot of the same one."""

import unittest
from collections import Counter
from unittest.mock import patch

from optional import lantern_latch_return_field as panel

DAY = panel.source.DAY


def score(changes, hours=24):
    times = (0, *(t for t, _ in changes))
    prices = (120, *(p for _, p in changes))
    first = next((t for t, p in changes if p and p <= 100), None)
    row = Counter(dict.fromkeys(panel.FIELDS, 0))
    panel.week(panel.source.Week(times, prices, 100, first), hours, row)
    panel.check(row, hours)
    return row


class Field(unittest.TestCase):
    def test_same_return_and_wrong_origin_after_another_edit(self):
        row = score(
            [(1, 99), (2, 100), (DAY + 7, 101), (DAY + 10, 98), (DAY + 11, 100)]
        )
        self.assertEqual(row["active"], 2)
        self.assertEqual(row["first"], 1)
        self.assertEqual(row["later"], 1)
        self.assertEqual(row["one_shot"], 1)
        self.assertEqual(row["endpoints"], 1)
        self.assertEqual(row["endpoints_wrong_origin"], 1)
        self.assertEqual(row["last_pair"], 0)
        self.assertEqual(row["either"], 1)
        self.assertEqual(row["history_later"], 1)
        self.assertEqual(row["same_total_return"], 1)
        self.assertEqual(row["fixed_anchor"], 7)
        self.assertEqual(row["repeated"], 5)

    def test_missing_price_holds_all_then_uses_a_clean_anchor(self):
        row = score([(1, None), (2, 95), (DAY * 2 + 1, 105), (DAY * 2 + 2, 97)])
        self.assertEqual(row["episodes"], 2)
        self.assertEqual(row["restorations"], 1)
        self.assertEqual(row["outage_visits"], 1)
        self.assertEqual(row["held_outage"], 1)
        self.assertEqual(row["fixed_after_hold"], 1)
        self.assertEqual(row["active"], 1)
        self.assertEqual(row["first"], 0)
        self.assertEqual(row["later"], 1)
        self.assertEqual(row["last_pair"], 1)
        self.assertEqual(row["endpoints"], 0)
        self.assertEqual(row["one_shot"], 1)

    def test_very_short_and_week_end_windows(self):
        path = [(1, 98), (DAY // 2, 101), (DAY * 7 - 1, 99)]
        day = score(path)
        short = score(path, 6)
        self.assertEqual(day["elapsed"], 1)
        self.assertEqual(day["history"], 1)
        self.assertEqual(day["history_later"], 1)
        self.assertEqual(short["elapsed"], 0)
        self.assertEqual(short["history"], 2)
        self.assertEqual(short["visits"], 28)
        self.assertEqual(score([(DAY, 98), (DAY * 2, 105)])["history"], 1)
        with self.assertRaises(ValueError):
            score([(DAY * 7, 99)])

    def test_memory_window_and_corrupted_implementation(self):
        edits = [(i, 104 + (i % 2)) for i in range(1, 32)]
        self.assertEqual(score([*edits, (32, 99)])["history"], 1)
        row = score([*edits, (32, 97), (33, 99)])
        self.assertEqual(row["window_visits"], 1)
        self.assertEqual(row["held_window"], 1)
        self.assertEqual(row["history"], 0)
        with (
            patch.object(panel, "retained", return_value=3),
            self.assertRaises(ValueError),
        ):
            score([(1, 99)])

    def test_saved_archive_panel(self):
        data = panel.read()
        day = data["hours"]["24"]["apr_jul_nov"]
        self.assertEqual(day["weeks"], 50995)
        self.assertEqual(day["active_weeks"], 14448)
        self.assertEqual(day["episodes"], 17813)
        day["history"] -= 1
        with self.assertRaises(ValueError):
            panel.verify(data)
