"""Station-level visit matching, including lost, merged and late signals."""

import unittest
from copy import deepcopy
from unittest.mock import patch

from optional import lantern_latch_pulse_budget_field as b

H = 3600
DAY = 24 * H


class Budget(unittest.TestCase):
    def test_every_supported_count_preserves_closing_check_and_unique_times(self):
        for n in range(113, 113 + 4 * 112 + 1):
            uniform, evening = b.uniform(n), b.evening(n)
            for ticks in (uniform, evening):
                self.assertEqual(len(ticks), n)
                self.assertEqual(ticks, sorted(set(ticks)))
                self.assertGreater(ticks[0], b.START)
                self.assertEqual(ticks[-1], b.END)
            gaps = [
                y - x for x, y in zip([b.START, *uniform[:-1]], uniform, strict=True)
            ]
            self.assertLessEqual(max(gaps) - min(gaps), 1)
            self.assertTrue(set(b.NOON).issubset(evening))

    def test_midpoint_days_and_more_than_one_extra_check_per_day(self):
        def extras(k):
            return sorted(t - b.START for t in set(b.evening(113 + k)) - set(b.NOON))

        self.assertEqual(extras(0), [])
        self.assertEqual(extras(2), [28 * DAY + 18 * H, 84 * DAY + 18 * H])
        daily = [i * DAY + 18 * H for i in range(112)]
        self.assertEqual(extras(112), daily)
        self.assertEqual(extras(113), sorted(daily + [56 * DAY + 6 * H]))
        for n in (112, 562, 113.0, True):
            with self.assertRaises(ValueError):
                b.evening(n)

    def test_only_actual_visits_determine_each_station_budget(self):
        doc = b.empty()
        # The first signal arrives at noon, the second can be lost, and
        # the last one arrives after the common closing check.
        times = [b.START + h * H for h in (0, 11, 13, 14, 16)] + [b.END]
        prices = [120, 100, 110, 99, 111, 98]
        with patch.object(
            b.wake, "omit", side_effect=lambda key: key == f"X:{times[3]}"
        ):
            b.replay_station(doc, "X", times, prices)
        self.assertEqual((doc["episodes"], doc["drops"]), (3, 3))
        for mode, extra, ended in (("all", 1, 0), ("individual", 0, 1)):
            rows = doc["modes"][mode]
            signal = rows["signal"]
            self.assertEqual((signal["merged"], signal["late"]), (1, 1))
            self.assertEqual((signal["extra"], signal["ended"]), (extra, ended))
            self.assertEqual(rows["matched_stations"], 1)
            for key in ("signal", "uniform", "evening"):
                self.assertEqual(rows[key]["visits"], 113 + extra)

    def test_mismatched_station_rejected_before_aggregation(self):
        for ticks in (b.NOON[:-1], (*b.NOON[:-1], b.NOON[-2])):
            with (
                patch.object(b, "uniform", return_value=list(ticks)),
                self.assertRaises(ValueError),
            ):
                b.replay_station(b.empty(), "no-change", [b.START], [120])

    def test_pinned_totals_and_equal_counts_in_both_loss_conditions(self):
        doc = b.read()
        self.assertEqual(doc["episodes"], 9329)
        for name, expected in (("all", (22, 275, 326)), ("individual", (63, 322, 344))):
            rows = doc["modes"][name]
            self.assertEqual(rows["matched_stations"], 3256)
            self.assertEqual(
                tuple(rows[k]["ended"] for k in ("signal", "uniform", "evening")),
                expected,
            )

    def test_changed_reference_budget_or_control_is_rejected(self):
        saved = b.read()
        for key in ("matched_stations", "max_extra", "uniform", "evening", "signal"):
            doc = deepcopy(saved)
            row = doc["modes"]["individual"]
            if key == "matched_stations":
                row[key] -= 1
            elif key == "max_extra":
                row[key] = 0
            else:
                row[key]["visits"] += 1
            with self.subTest(key=key), self.assertRaises(ValueError):
                b.validate(doc)
        for key in ("PIN", "PLAN_SHA"):
            with patch.object(b, key, "0" * 64), self.assertRaises(ValueError):
                b.read()
