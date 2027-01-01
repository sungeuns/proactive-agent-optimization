"""Regression checks for archive units and the temporal transfer test."""

import unittest
from copy import deepcopy
from unittest.mock import patch

from optional import lantern_latch_pulse_gap_years as y


class EarlierYears(unittest.TestCase):
    def test_annual_format_is_explicit(self):
        self.assertEqual(
            y.normalize("2019", [y.source.amount("1328"), y.source.amount("999")]),
            [1328, 999],
        )
        self.assertEqual(
            y.normalize("2022", [y.source.amount("1.572"), y.source.amount("2")]),
            [1572, 2000],
        )
        for year, values in (
            ("2019", [1328]),
            ("2019", [20_000_000]),
            ("2000", [1333]),
            ("2019", []),
        ):
            with self.assertRaises(ValueError):
                y.normalize(year, values)

    def test_reconcile_two_replays_and_extra_wakes(self):
        with patch.object(y.field, "histories", side_effect=AssertionError):
            d = y.read()
        for year, expected in (
            ("2019", (1498, 3384, 2736, 2687, 49, 3096, 3380, 3282)),
            ("2022", (2866, 8635, 7140, 7126, 14, 8251, 8634, 8277)),
        ):
            p = d["panels"][year]["events"]
            now = y.early.totals(d, years=(year,))
            lost = y.early.totals(d, mode="h6_lost", years=(year,))
            self.assertEqual(
                (
                    p["stations"],
                    p["episodes"],
                    p["found"],
                    p["daily"],
                    p["missed_intraday"],
                    now["arms"]["fixed"]["found"],
                    now["arms"]["private"]["found"],
                    lost["arms"]["private"]["found"],
                ),
                expected,
            )
            self.assertEqual(now["close"], p["found"])
            self.assertEqual(p["daily"] + p["missed_intraday"], p["found"])
            self.assertEqual(p["wrong"] + p["duplicates"], 0)
            self.assertGreater(p["full_csv"], p["event_csv"])
            self.assertGreater(p["event_csv"], p["daily_csv"])
            self.assertEqual(
                now["arms"]["private"]["wakes"], now["arms"]["private_matched"]["wakes"]
            )

    def test_reject_inconsistent_evidence(self):
        original = y.read()
        for key in (
            "event_rows",
            "episodes",
            "found",
            "wrong",
            "duplicates",
            "daily_rows",
        ):
            d = deepcopy(original)
            d["panels"]["2019"]["events"][key] += 1
            with self.assertRaises(ValueError):
                y.check(d)
        d = deepcopy(original)
        d["panels"]["2022"]["rows"]["20"]["close"] += 1
        with self.assertRaises(ValueError):
            y.check(d)
        with patch.object(y, "PIN", "0" * 64), self.assertRaises(ValueError):
            y.read()
