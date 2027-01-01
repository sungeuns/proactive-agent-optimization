"""Negative controls for repeated receipts and independent price episodes."""

import unittest
from itertools import groupby, product

from optional import lantern_latch_receipt_field as study


def trace(totals, stride=1):
    return study.observe([(x, 0) for x in totals], stride)


class Receipts(unittest.TestCase):
    def test_weekly_results_and_integrity(self):
        doc = study.read()
        for year, n, target, revisits, lost, dups in (
            ("1", 5144, 731, 710, 10, 246),
            ("2", 5175, 412, 326, 6, 95),
        ):
            frame = doc["runs"][year]["7"]
            counts = frame["counts"]
            self.assertEqual(counts["tracks"], n)
            self.assertEqual(counts["open_at_visit"], target)
            self.assertEqual(counts["still_active"], revisits)
            retries = frame["outcomes"]["refresh"]["1"]
            self.assertEqual(retries["amount"]["duplicates"], dups)
            self.assertEqual(retries["two"]["missed"], lost)
            self.assertEqual(retries["revision"]["duplicates"], revisits)
            self.assertEqual(retries["none"]["duplicates"], target + 2 * revisits)
            self.assertEqual(retries["origin"]["first"], target)
            for retry in study.RETRIES:
                rows = frame["outcomes"]["entry"][str(retry)]
                self.assertEqual(rows["origin"], rows["revision"])
                self.assertEqual(rows["none"]["duplicates"], retry * target)
        doc["runs"]["1"]["7"]["outcomes"]["refresh"]["4"]["origin"]["duplicates"] = 1
        with self.assertRaises(ValueError):
            study.check(doc)

    def test_amount_can_suppress_next_sale_and_repeat_an_existing_one(self):
        counts, events = trace([100, 95, 94, 100, 95, 93])
        self.assertEqual(counts["open_at_visit"], 2)
        self.assertEqual(counts["still_changed"], 2)
        self.assertEqual(
            study.receipt(events, 1, "amount"),
            {"first": 1, "late": 1, "missed": 0, "displays": 3, "duplicates": 1},
        )
        self.assertEqual(study.receipt(events, 1, "none")["duplicates"], 6)
        self.assertEqual(study.receipt(events, 1, "sku")["missed"], 1)
        for policy in ("origin", "prior", "two"):
            self.assertEqual(
                study.receipt(events, 4, policy),
                {"first": 2, "late": 0, "missed": 0, "displays": 2, "duplicates": 0},
            )

    def test_intermediate_exit_with_identical_final_price_after_two_changes(self):
        # At visits 3 and 6 the price is 90. Day 4 ended the first episode.
        counts, events = trace([100, 100, 100, 90, 99, 94, 90], 3)
        self.assertEqual(counts["merged_same_pair"], 1)
        for policy in ("prior", "two", "amount"):
            self.assertEqual(study.receipt(events, 1, policy)["missed"], 1)
        self.assertEqual(study.receipt(events, 4, "origin")["first"], 2)
        _, recent = trace([100, 100, 100, 90, 99, 90, 90], 3)
        self.assertEqual(study.receipt(recent, 1, "two")["first"], 2)
        self.assertEqual(study.receipt(recent, 1, "prior")["first"], 1)

    def test_no_stale_attempts_and_no_crossing(self):
        counts, events = trace([100, 90, 96, 100, 100], 2)
        self.assertEqual(counts["expired"], 1)
        self.assertEqual(counts["inactive"], 2)
        self.assertEqual(events, [])
        for policy in study.POLICIES:
            self.assertEqual(sum(study.receipt(events, 4, policy).values()), 0)
        counts, events = study.observe([(90, 10), (90, 5), (88, 7)], 1)
        self.assertEqual(counts["only_fee"], 1)
        self.assertEqual(counts["still_changed"], 0)
        self.assertEqual(study.receipt(events, 0, "origin")["displays"], 1)

    def test_first_valid_day_fixed_missing_flag_and_censoring(self):
        series = {i: (90, 10, True, False) for i in range(5, 42)}
        self.assertEqual(study.timeline(series), [(90, 10)] * 22)
        self.assertIsNone(study.timeline({}))
        series[7] = (90, 10, False, False)
        self.assertIsNone(study.timeline(series))
        del series[7]
        self.assertIsNone(study.timeline(series))
        self.assertIsNone(study.timeline({i: v for i, v in series.items() if i >= 21}))

    def test_all_short_paths_against_grouped_eligible_runs(self):
        for changes in product((94, 95, 96), repeat=6):
            prices = [100, *changes]
            runs = [
                set(days)
                for valid, days in groupby(range(7), lambda i, p=prices: p[i] <= 95)
                if valid
            ]
            for stride in (1, 2, 3, 6):
                visits = set(range(stride, 7, stride))
                expected = [min(days) for days in runs if visits.intersection(days)]
                counts, events = trace(prices, stride)
                self.assertEqual(counts["started"], len(runs))
                self.assertEqual(
                    [row[3]["origin"] for row in events if row[2]], expected
                )
                self.assertEqual(
                    study.receipt(events, 1, "origin")["displays"], len(expected)
                )
                self.assertEqual(
                    study.receipt(events, 0, "revision")["duplicates"],
                    counts["still_active"],
                )
