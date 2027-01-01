"""Recovery boundary cases, independent flush calculations and locked outcomes."""

import unittest
from copy import deepcopy

from optional import lantern_latch_pulse_gap_recovery as study

D, W = 86400, 604800


def blank():
    return dict.fromkeys(study.FIELDS, 0)


class Recovery(unittest.TestCase):
    def test_exact_period_edge_belongs_to_next_batch(self):
        start = 2 * D
        row = blank()
        records = [
            (start - 1, True),
            (start, True),
            (start + 7199, False),
            (start + 7200, True),
        ]
        batches = set()
        checks = study.recover(row, records, 5, 2, 0, batches)
        self.assertEqual(checks, (start - 1, start + 7200, start + 14400, W))
        self.assertEqual(len(batches), 2)
        self.assertEqual(
            (row["sent"], row["repeated"], row["irrelevant_repeated"]), (4, 3, 1)
        )
        self.assertEqual((row["max_wait"], row["wait_seconds"]), (7200, 14401))

    def test_correlated_arrivals_share_a_check(self):
        # On day 2 two missed frames are flushed at day 3 midnight. A normal
        # frame hits the receiver then as well.
        signals = [(2 * D + 1, True), (3 * D - 1, True), (3 * D, True)]
        row = blank()
        checks = study.recover(row, signals, 5, 24, 0, set())
        self.assertEqual(checks, (3 * D, W))
        self.assertEqual(row["lag_over3h"], 1)
        self.assertEqual(row["repeated"], 2)
        self.assertEqual(
            study.recover(blank(), signals, 5, "none", 0, set()), (3 * D, W)
        )
        self.assertEqual(
            study.recover(blank(), signals, 5, "clean", 0, set()),
            (2 * D + 1, 3 * D - 1, 3 * D, W),
        )

    def test_late_weekly_spill_counts_bytes_once_without_stealing_next_weeks_slot(self):
        row = blank()
        batches = set()
        self.assertEqual(study.recover(row, [(W - 30, True)], 5, 2, 10, batches), (W,))
        self.assertEqual(study.recover(row, [(1, True)], 6, 2, 10, batches), (7200, W))
        self.assertEqual(batches, {6 * W + 7200})
        self.assertEqual((row["repeated"], row["late_signals"]), (2, 1))

    def test_independent_scan_of_flush_clocks_with_actual_network_delay(self):
        signals = [
            (t, True)
            for t in (
                1,
                2 * D - 600,
                2 * D,
                2 * D + 1,
                2 * D + 3600,
                3 * D - 1,
                3 * D,
                W,
            )
        ]
        for delay in study.DELAYS:
            for p in (1, 2, 3, 6, 24):
                for week in range(4, 24):
                    expected = {W}
                    for stamp, _ in signals:
                        t = stamp + delay * 60
                        if t >= W:
                            continue
                        day = t // D
                        if (week * 7 + day) % 5 == 2:
                            t = next(
                                s
                                for s in range(day * D, (day + 1) * D + 1, p * 3600)
                                if s > t
                            )
                        expected.add(t)
                    actual = study.recover(blank(), signals, week, p, delay, set())
                    self.assertEqual(actual, tuple(sorted(expected)))

    def test_three_hour_inclusion_and_fourteen_extra_check_limit(self):
        row = blank()
        study.recover(
            row, [(2 * D - 3600, True), (2 * D - 3601, True)], 5, 2, 60, set()
        )
        self.assertEqual(
            (row["lost"], row["max_wait"], row["lag_over3h"]), (1, 7200, 0)
        )
        checks = study.recover(
            blank(), [(i, True) for i in range(1, 24)], 5, 2, 0, set()
        )
        self.assertEqual(checks, (*range(1, 15), W))

    def test_primary_resilience_and_hidden_empty_checks(self):
        doc = study.read()
        for years, expected in (
            (study.MAIN, (35773, 21901, 61933, 990928, 38996, 250992, 26, 96)),
            (study.EXTRA, (5004, 2679, 6199, 99184, 4453, 39984, 7, 1)),
        ):
            r = study.totals(doc, selected=years)
            keys = (
                "requests",
                "both_within3h",
                "repeated",
                "repeated_bytes",
                "batches",
                "backup_checks",
                "clean_only",
                "recovery_only",
            )
            self.assertEqual(tuple(r[k] for k in keys), expected)
            self.assertEqual(r["max_wait"], 7200)
            self.assertEqual(r["lag_over3h"], 0)
            self.assertTrue(r["paired_target"])
            self.assertFalse(r["all_checks_target"])
            self.assertEqual(r["empty_checks"] + r["batches"], r["backup_checks"])
            self.assertEqual(r["received"], r["sent"])
            self.assertEqual(r["wire_bytes"], 16 * (r["sent"] + r["repeated"]))
            self.assertEqual(r["both_clean"] + r["clean_only"], r["clean_within3h"])
            self.assertEqual(r["both_clean"] + r["recovery_only"], r["within3h"])

    def test_grid_checks_cost_and_delay_limits(self):
        doc = study.read()
        for years in (study.MAIN, study.EXTRA):
            for d in study.DELAYS:
                clean = study.totals(doc, "clean", d, years)
                none = study.totals(doc, "none", d, years)
                self.assertEqual(clean["lost"], 0)
                self.assertEqual(none["repeated"], 0)
                self.assertFalse(none["paired_target"])
                for period in (1, 2, 3, 6, 24):
                    r = study.totals(doc, period, d, years)
                    self.assertEqual(r["repeated"], none["lost"])
                    self.assertEqual(r["received"], clean["received"])
                    self.assertLessEqual(r["mean_lag"], period * 3600 + d * 60)
                    self.assertEqual(
                        r["late"] + r["missed"] + r["within3h"], r["episodes"]
                    )
                    self.assertEqual(
                        r["hourly_only"] + r["both_within3h"], r["hourly_within3h"]
                    )
                    self.assertEqual(
                        r["all_checks_target"],
                        period == 3 and (d < 60 or years == study.EXTRA),
                    )

    def test_detects_impossible_or_corrupted_totals(self):
        doc = study.read()
        for k in (
            "requests",
            "repeated",
            "both_within3h",
            "batches",
            "max_wait",
            "lag_over3h",
            "irrelevant_repeated",
            "both_clean",
        ):
            bad = deepcopy(doc)
            bad["panels"]["2025"]["rows"]["0"]["2"][k] = 10**8
            with self.subTest(key=k), self.assertRaises(ValueError):
                study.check(bad)
