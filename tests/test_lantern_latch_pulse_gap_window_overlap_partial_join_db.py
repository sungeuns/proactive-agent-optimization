"""Synthetic hourly fixtures for the independent SQLite registration replay."""

import unittest
from unittest.mock import patch

from optional import lantern_latch_pulse_gap_window_overlap_partial_join_db as trial


def week(prefix):
    return prefix.ljust(168, "-")


class RegistrationReplay(unittest.TestCase):
    def test_fresh_join_after_terminal_gap_does_not_revive_prior_watch(self):
        rows = [week("HHL-HHL"), week("----HHL")]
        self.assertEqual(
            trial.replay(rows, 2, False, True),
            ({0: 1, 1: 5}, {0: 5}, {(0, 2), (1, 6)}),
        )
        self.assertEqual(
            trial.replay(rows, 2, False, False),
            ({0: 1}, {0: 5}, {(0, 2)}),
        )
        self.assertEqual(
            trial.replay(rows, 2, True, True),
            ({0: 1, 1: 5}, {}, {(0, 2), (0, 6), (1, 6)}),
        )

    def test_exact_overlap_vs_first_disjoint_sheet(self):
        # Last initial sheet ends at hour 2. Hour 9 still contains that stamp.
        first = week("HHL")
        for start in (9, 10):
            later = week("-" * (start - 7) + "H" * 8 + "L")
            with self.subTest(start=start):
                self.assertEqual(
                    trial.replay([first, later], 8, False, True),
                    (
                        {0: 1, 1: start},
                        {} if start == 9 else {0: 10},
                        {(0, 2), (1, start + 1)},
                    ),
                )

    def test_last_hour_registration_and_return_never_backfill(self):
        rows = ["-" * 166 + "HL", "HH" + "-" * 164 + "HL"]
        self.assertEqual(trial.replay(rows, 2, True, True), ({1: 1, 0: 167}, {}, set()))
        self.assertEqual(trial.replay(rows, 2, True, False), ({1: 1}, {}, set()))
        self.assertEqual(trial.replay(rows[:1], 2, False, False), ({}, {}, set()))
        self.assertEqual(trial.replay(rows[:1], 2, False, True), ({0: 167}, {}, set()))

    def test_full_group_keeps_source_indices_and_no_phantom_closure_at_week_end(self):
        rows = [week("HHL") if i % 17 == 0 else week("HLH") for i in range(500)]
        self.assertEqual(
            trial.replay(rows, 8, False, True),
            (dict.fromkeys(range(500), 1), {}, {(i, 2) for i in range(0, 500, 17)}),
        )

    def test_rejects_incorrect_review_amount_or_clock(self):
        real = trial.reader.handle
        for field in ("observed", "over_at", "total"):

            def changed(*args, field=field, **kwargs):
                result = real(*args, **kwargs)
                if result["0"]["status"] == "review":
                    result["0"][field] -= 1
                return result

            with (
                self.subTest(field=field),
                patch.object(trial.reader, "handle", changed),
                self.assertRaises(ValueError),
            ):
                trial.replay([week("HHL")], 2, False, True)
