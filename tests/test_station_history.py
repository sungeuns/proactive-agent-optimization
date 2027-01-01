"""Small synthetic station timelines and frozen aggregate checks, without the archive."""

import json
import unittest
from unittest.mock import patch
from xml.etree import ElementTree

from optional import station_history as history

DAY = 86400
WEEK = 7 * DAY


def timeline(body):
    return history.trace(ElementTree.fromstring("<pdv>" + body + "</pdv>"))


class StationInputTests(unittest.TestCase):
    def test_local_labels_require_a_whole_second_without_an_offset(self):
        self.assertEqual(history.instant("2025-01-08T00:00:01"), WEEK + 1)
        for label in (
            "2025-01-01",
            "2025-01-01 00:00:00.0000001",
            "2025-01-01T00:00:00Z",
            "2025-01-01 00:00:00+01:00",
            "2025-02-29 01:00:00",
        ):
            with self.subTest(label=label), self.assertRaises(ValueError):
                history.instant(label)

    def test_exact_cents_for_ten_litres(self):
        for value, cents in (
            ("0", 0),
            ("0.001", 1),
            ("1", 1000),
            ("1.7", 1700),
            ("1.68", 1680),
            ("1.009", 1009),
            ("1.999", 1999),
        ):
            self.assertEqual(history.amount(value), cents)
        for value in (
            "1.0001",
            "1.2e0",
            "1,750",
            "1.",
            ".99",
            "-0.001",
            " 1",
            "１.０１",
        ):
            with self.subTest(value=value), self.assertRaises(ValueError):
                history.amount(value)

    def test_same_second_and_wrong_fuel(self):
        quote = '<prix id="1" nom="Gazole" maj="2025-01-01 00:00:00" valeur="1.7"/>'
        self.assertEqual(
            timeline(quote + quote.replace("1.7", "1.700")), ([0], [0], [1700])
        )
        self.assertIsNone(timeline(quote.replace('id="1"', 'id="2"')))
        for bad in (
            quote + quote.replace("1.7", "1.701"),
            quote.replace("Gazole", "SP95"),
            quote
            + '<rupture id="1" debut="2025-01-02 00:00:00" fin="2025-01-02 00:00:00"/>',
        ):
            with self.assertRaises(ValueError):
                timeline(bad)

    def test_intersect_overlapping_closure_stockout_and_adjacent_gap(self):
        data = timeline("""
          <prix id="1" nom="Gazole" maj="2025-01-01 00:00:00" valeur="1.700"/>
          <prix id="1" nom="Gazole" maj="2025-01-01 00:00:04" valeur="1.670"/>
          <prix id="1" nom="Gazole" maj="2025-01-01 00:00:12" valeur="1.670"/>
          <rupture id="2" debut="2025-01-01 00:00:01"/>
          <rupture id="1" debut="2025-01-01 00:00:02" fin="2025-01-01 00:00:05"/>
          <fermeture debut="2025-01-01 00:00:04" fin="2025-01-01 00:00:08"/>
          <rupture id="1" debut="2025-01-01 00:00:08" fin="2025-01-01 00:00:10"/>
          <fermeture/>
          <fermeture debut="2025-01-01 00:00:16"/>
          <prix id="1" nom="Gazole" maj="2025-01-01 00:00:20" valeur="1.600"/>
        """)
        # The discount first becomes observable only after every gap has ended.
        self.assertEqual(
            data, ([0, 4, 12, 20], [0, 2, 10, 16], [1700, None, 1670, None])
        )
        self.assertEqual(history.window(data, 0).first, 10)
        self.assertIsNone(history.window(data, 4))
        self.assertIsNone(history.window(data, 20))

    def test_enrollment_age_threshold_and_end_boundary(self):
        data = timeline("""
          <prix id="1" nom="Gazole" maj="2025-01-01 00:00:00" valeur="1.700"/>
          <prix id="1" nom="Gazole" maj="2025-01-08 00:00:10" valeur="1.681"/>
          <prix id="1" nom="Gazole" maj="2025-01-08 00:00:20" valeur="1.680"/>
          <prix id="1" nom="Gazole" maj="2025-01-15 00:00:00" valeur="1.400"/>
        """)
        self.assertEqual(
            history.window(data, WEEK), ((0, 10, 20), (1700, 1681, 1680), 1680, 20)
        )
        self.assertIsNone(history.window(data, WEEK + 1))
        # A new observation exactly at enrollment resets the reference price.
        later = history.window(data, WEEK + 20)
        self.assertEqual((later.ceiling, later.first), (1660, WEEK - 20))
        unavailable = timeline(
            '<prix id="1" nom="Gazole" maj="2025-01-01 00:00:00" valeur="0"/>'
        )
        self.assertIsNone(history.window(unavailable, 0))
        refreshed = ([0, WEEK], [0], [1700])
        self.assertEqual(
            history.window(refreshed, WEEK + 1), ((0,), (1700,), 1680, None)
        )


class StationPolicyTests(unittest.TestCase):
    def test_cap_includes_unsuccessful_checks_and_restock_is_a_cut(self):
        w = history.Week(
            (0, 100, 200, 300, 400), (1700, 1710, None, 1690, 1680), 1680, 400
        )
        self.assertEqual(history.run(w, "any", 2, lag=0), (False, False, False, 2))
        self.assertEqual(history.run(w, "any", 7, lag=0), (True, True, False, 4))
        self.assertEqual(history.run(w, "cut", 2, lag=0), (True, True, False, 2))
        self.assertEqual(history.run(w, "amount", 2, lag=0), (True, True, False, 1))
        negative = history.Week((0,), (1700,), 1680, None)
        self.assertEqual(history.run(negative, "amount").reads, 0)
        self.assertEqual(history.run(negative, "fixed").reads, 7)
        self.assertEqual(
            list(history.checks(negative, "fixed", 2, 11, 0)),
            [DAY + 39600, 4 * DAY + 39600],
        )

    def test_display_must_precede_both_timely_and_permission_cutoffs(self):
        w = history.Week((0, 100), (1700, 1680), 1680, 100)
        self.assertEqual(history.run(w, "amount", lag=884), (True, True, False, 1))
        self.assertEqual(history.run(w, "amount", lag=885), (True, False, False, 1))
        for remaining, expected in (
            (615, (False, False, False, 0)),
            (616, (True, True, False, 1)),
        ):
            at = WEEK - remaining
            self.assertEqual(
                history.run(history.Week((0, at), (1700, 1680), 1680, at), "amount"),
                expected,
            )

    def test_correction_at_read_or_display_counts_the_new_state(self):
        # Opening at 100, delayed read at 700 and display at 715.
        def result(at, corrected):
            w = history.Week(
                (0, 100, at, 1200), (1700, 1680, corrected, 1650), 1680, 100
            )
            return history.run(w, "amount")

        self.assertEqual(result(700, 1690), (True, False, False, 2))
        self.assertEqual(result(700, 1670), (True, True, False, 1))
        for correction in (None, 1670, 1690):
            self.assertEqual(result(715, correction), (False, False, True, 1))
        self.assertEqual(result(716, None), (True, True, False, 1))

    def test_training_tie_freezes_earliest_hour_before_holdout(self):
        train = history.Week(
            (0, 8 * 3600, 10 * 3600), (1700, 1680, 1700), 1680, 8 * 3600
        )
        later = history.Week(
            (0, 12 * 3600, 13 * 3600), (1700, 1680, 1700), 1680, 12 * 3600
        )
        panels = [[train], [later], [later], [later]]
        with patch.object(history, "load", return_value=({}, panels)):
            result = history.report()
        self.assertEqual(result["training"]["hour"], 8)
        seven = result["heldout"]["by_budget_vs_trained"]["7"]
        self.assertEqual(seven["trained"]["correct"], 0)
        self.assertEqual((seven["noon"]["correct"], seven["noon"]["gained"]), (3, 3))


class StationReportTests(unittest.TestCase):
    def test_frozen_panels_budgets_and_lag_pairings(self):
        report = json.loads(history.REPORT.read_bytes())
        self.assertTrue(report["simulated_notifications"])
        self.assertEqual(report["archive_sha256"], history.DIGEST)
        training, held = report["training"], report["heldout"]
        hours = training["correct_by_hour"]
        self.assertEqual(len(hours), 24)
        self.assertEqual(training["hour"], hours.index(max(hours)))
        self.assertEqual((training["watches"], training["hour"]), (16382, 11))
        self.assertEqual((held["watches"], held["eligible"]), (50995, 14448))
        budgets, lags = held["by_budget_vs_trained"], held["by_lag_vs_any"]
        self.assertEqual(set(budgets), {"2", "7"})
        self.assertEqual(set(lags), {"0", "60", "600", "1800", "21600"})

        def check(arms, reference, cap):
            baseline = arms[reference]["correct"]
            self.assertEqual(
                (arms[reference]["gained"], arms[reference]["lost"]), (0, 0)
            )
            for r in arms.values():
                self.assertEqual(r["correct"] - baseline, r["gained"] - r["lost"])
                self.assertLessEqual(r["timely"], r["correct"])
                self.assertLessEqual(r["correct"] + r["incorrect"], held["eligible"])
                self.assertLessEqual(r["correct"] + r["incorrect"], r["reads"])
                self.assertLessEqual(r["reads"], held["watches"] * cap)

        for cap, arms in budgets.items():
            check(arms, "trained", int(cap))
        for arms in lags.values():
            check(arms, "any", 7)
        for method in ("any", "cut", "amount"):
            for field in ("correct", "timely", "incorrect", "reads"):
                self.assertEqual(
                    lags["600"][method][field], budgets["7"][method][field]
                )
        blocks = held["blocks"]
        for key in ("watches", "eligible"):
            self.assertEqual(sum(b[key] for b in blocks), held[key])
        self.assertEqual(
            sum(b["trained"] for b in blocks), budgets["7"]["trained"]["correct"]
        )
        for key, value in budgets["7"]["amount"].items():
            self.assertEqual(sum(b["amount"][key] for b in blocks), value)
