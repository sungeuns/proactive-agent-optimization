"""Tiny paired price paths for quantity wording and the daily CSV replay."""

import unittest
from collections import Counter
from itertools import product
from unittest.mock import patch

from optional import catch_renew_dailywatch_deals as deals
from optional import catch_renew_dailywatch_replay as replay

# A twice, B once. The offer total of 90 makes exactly 100 with B.
HIGH = (50, 10, 0, 0)
DEAL = (50, 10, 90, 0)
LOW = (45, 10, 0, 0)


def tally(days, period=1, history=False):
    (run,) = deals.spells(days, False)
    return deals.tally(run, 100, period, history)


def audit(days):
    stats = Counter()
    replay.audit(2026, days, 100, stats)
    return stats


class DealWindows(unittest.TestCase):
    def test_uncertain_offer_or_missing_day_breaks_evidence(self):
        for gap in (None, (50, 10, None, 0), (50, 10, 90, None), (50, 10, 90, 18)):
            runs = list(deals.spells([HIGH, gap, DEAL], False))
            self.assertEqual(runs, [[(50, 10, 110)], [(50, 10, 100)]])
            self.assertFalse(
                any(deals.tally(r, 100, 1, False)["opportunities"] for r in runs)
            )

    def test_strict_excludes_total_not_above_single_price(self):
        days = [HIGH, (50, 10, 50, 0), (50, 10, 49, 0), (50, 10, 51, 0), DEAL]
        self.assertEqual(len(next(deals.spells(days, False))), 5)
        self.assertEqual(
            list(deals.spells(days, True)),
            [[(50, 10, 110)], [(50, 10, 61), (50, 10, 100)]],
        )

    def test_first_credit_counts_once_even_with_late_repeats(self):
        values = tally([HIGH, DEAL, LOW, DEAL, LOW])
        for key in (
            "opportunities",
            "sameBoth",
            "hiddenAtStart",
            "exact",
            "unit",
            "both",
            "duplicate",
        ):
            self.assertEqual(values[key], 1, key)
        # Late counts signals, including a duplicate, not distinct opportunities.
        self.assertEqual(values["late"], 2)
        self.assertEqual(values["outside"], 0)
        self.assertEqual(values["neverCheapAtUnit"], 0)

    def test_initial_live_window_cannot_earn_credit(self):
        values = tally([DEAL, LOW, HIGH, DEAL, HIGH])
        self.assertEqual(values["outside"], 1)
        self.assertEqual(values["unit"], 0)
        self.assertEqual(values["late"], 0)
        self.assertEqual(values["onlyExact"], 1)
        self.assertEqual(values["neverCheapAtUnit"], 1)

    def test_distinct_spell_matches_not_just_signal_counts(self):
        # A prior quantity offer is visible at registration. The unit-only
        # endpoint sees a change by day 2 but the deal endpoint needs history.
        days = [DEAL, HIGH, LOW, HIGH, DEAL]
        endpoints = tally(days, 2)
        self.assertEqual(
            (endpoints["onlyUnit"], endpoints["onlyExact"], endpoints["both"]),
            (1, 0, 0),
        )
        historical = tally(days, 2, True)
        self.assertEqual(
            (historical["onlyUnit"], historical["onlyExact"], historical["both"]),
            (0, 1, 1),
        )

    def test_daily_credits_match_each_real_interval(self):
        for days in product((HIGH, DEAL, LOW), repeat=5):
            observed = tally(days)
            windows = []
            for i in range(1, len(days)):
                if days[i - 1] == HIGH and days[i] != HIGH:
                    stop = next(
                        (k for k in range(i + 1, len(days)) if days[k] == HIGH),
                        len(days),
                    )
                    windows.append(days[i:stop])
            unit = sum(LOW in interval for interval in windows)
            self.assertEqual(observed["exact"], len(windows))
            self.assertEqual(observed["unit"], unit)
            self.assertEqual(observed["onlyExact"], len(windows) - unit)
            self.assertEqual(observed["neverCheapAtUnit"], len(windows) - unit)


class DailyReplay(unittest.TestCase):
    def test_unit_quotes_keep_original_date_and_ignore_offer_amounts(self):
        rows = replay.csv(2026, [None] * 30 + [DEAL, None, LOW], "Store", ("X", "Y"))
        self.assertEqual(
            rows.decode().splitlines(),
            [
                "day,shop,sku,price_minor",
                "2026-10-31,Store,X,50",
                "2026-10-31,Store,Y,10",
                "2026-11-02,Store,X,45",
                "2026-11-02,Store,Y,10",
            ],
        )
        self.assertEqual(audit([HIGH, DEAL])["candidates"], 0)
        self.assertEqual(tally([HIGH, DEAL])["exact"], 1)

    def test_no_return_across_gap_and_no_days(self):
        self.assertEqual(audit([None, None]), Counter(noDays=1))
        v = audit([HIGH, None, None, LOW])
        self.assertEqual((v["baseline"], v["checked"], v["candidates"]), (2, 0, 0))
        self.assertEqual((v["days7"], v["rows7"], v["runs7"]), (2, 4, 2))

    def test_gap_and_calendar_tail_differ_from_expired_offer(self):
        v = audit([HIGH, LOW, None, None, HIGH, LOW, HIGH, LOW])
        self.assertEqual(
            (v["candidates"], v["opportunities7"], v["missed7"]), (3, 3, 3)
        )
        self.assertEqual((v["tailGap"], v["tailEnd"]), (1, 1))
        reached = audit([LOW, HIGH] + [LOW] * 6)
        self.assertEqual(
            (reached["history7"], reached["html7"], reached["recovered7"]), (1, 0, 1)
        )
        self.assertEqual(reached["tailEnd"], 0)

    def test_simultaneous_prices_do_not_invent_a_return(self):
        for first, second, label in (
            ((50, 20, 0, 0), (40, 40, 0, 0), "AfirstFalseLow"),
            ((40, 40, 0, 0), (50, 20, 0, 0), "BfirstFalseLow"),
            ((40, 20, 0, 0), (45, 10, 0, 0), "AfirstFalseReturn"),
            ((45, 10, 0, 0), (40, 20, 0, 0), "BfirstFalseReturn"),
        ):
            v = audit([first, second])
            self.assertEqual((v["bothChanged"], v[label], v["candidates"]), (1, 1, 0))
            self.assertEqual(sum(n for k, n in v.items() if "False" in k), 1)


class AggregateChecks(unittest.TestCase):
    def test_small_cohort_checked_against_saved_reference(self):
        # 106 * .95 floors to 100. Distinguish deal-only and unit-only series.
        source = {
            "cohorts": [
                {
                    "meta": {"year": 2026},
                    "pairs": [
                        ["S", 106, 110, [HIGH] + [DEAL] * 7],
                        ["S", 106, 110, [HIGH, None, LOW]],
                    ],
                }
            ]
        }
        reference = deals.study.report(source)
        with (
            patch.object(deals, "load", return_value=source),
            patch.object(replay, "load", return_value=source),
            patch.object(deals.study, "OUT") as artifact,
        ):
            artifact.read_bytes.return_value = deals.encode(reference)
            self.assertEqual(
                deals.report()["scenarios"]["main7history"]["all"]["exact"], 1
            )
            self.assertEqual(replay.run()["all"]["candidates"], 0)
            cases = reference["year"]["2026"]["cases"]
            cases["deals"]["history"] += 1
            cases["every7"]["history"] += 1
            artifact.read_bytes.return_value = deals.encode(reference)
            with self.assertRaises(ValueError):
                deals.report()
            with self.assertRaises(ValueError):
                replay.run()
