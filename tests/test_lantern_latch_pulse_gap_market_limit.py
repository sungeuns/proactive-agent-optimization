"""Censoring, held-out schedules and cap attribution without source listings."""

import unittest
from itertools import combinations, product

from optional import lantern_latch_pulse_gap_market_limit as m


class WeeklyLimits(unittest.TestCase):
    def test_clock_only_uses_arrivals_and_weekly_close(self):
        stream = [(2, False), (3, True), (6, True), (8, True), (m.WEEK - 600, True)]
        self.assertEqual(m.schedule(stream, 10, 2), ((603, 606, m.WEEK), 1))
        self.assertEqual(m.schedule(stream, 10, None), ((603, 606, 608, m.WEEK), 0))
        self.assertEqual(
            m.schedule(stream, 0, None), ((3, 6, 8, m.WEEK - 600, m.WEEK), 0)
        )
        for limit in (14, 28, 56):
            arrivals = [(i, True) for i in range(100)]
            ticks, denied = m.schedule(arrivals, 60, limit)
            self.assertEqual(ticks, (*range(3600, 3600 + limit), m.WEEK))
            self.assertEqual(denied, 100 - limit)

    def test_censoring_bounds_match_all_possible_per_listing_assignments(self):
        spans = [(i, i + 1, i + 2, 3600) for i in range(3)] + [(0, 3, 4, 5)]
        for count in range(4):
            watches = [(0, spans, 0, 0, count, 1, []), (0, spans, 0, 0, 1, 1, [])]
            possibilities = [
                set(pair) | {j}
                for pair in combinations(range(3), count)
                for j in range(4, 7)
            ]
            for bits in product((False, True), repeat=8):
                missed = {i for i, b in enumerate(bits) if b}
                actual = [len(missed & s) for s in possibilities]
                self.assertEqual(m.bounds(watches, missed), (min(actual), max(actual)))
        with self.assertRaises(ValueError):
            m.bounds([(0, spans, 0, 0, 4, 1, [])], {0, 1})

    def test_every_short_visit_set_vs_direct_scan(self):
        spans = [
            (-1, 0, 1, 2),
            (0, 1, 10800, 10801),
            (0, 1, 10800, 10801),
            (1, 10800, 10801, 10802),
            (2, 10802, 10805, 10806),
            (m.WEEK - 2, m.WEEK - 1, m.WEEK - 1, m.WEEK + 1),
        ]
        for bits in product((False, True), repeat=6):
            visits = [
                s
                for s, b in zip((0, 1, 2, 10800, 10801, 10802), bits, strict=True)
                if b
            ] + [m.WEEK]
            expected = [set(), set(), set()]
            for i, (a, b, c, d) in enumerate(spans):
                for t in visits:
                    if b <= t < d:
                        expected[0].add(i)
                        if t - b <= 10800:
                            expected[1].add(i)
                        if t <= c and t - a <= 10800:
                            expected[2].add(i)
            self.assertEqual(m.score(spans, visits), tuple(expected))

    def test_eleven_short_windows_are_not_charged_to_the_cap(self):
        # The first 11 have ended before a 10-minute delay elapses. These
        # signals still exhaust 11 slots. At 14 visits, three live entries fit.
        entries = []
        edits = []
        for i in range(20):
            t = i * 7200 + 42
            edits.append((t, 110, 99))
            end = t + 500 if i < 11 else t + 1500
            entries.append((t - 3600, t, end - 1, end))
        out = m.blank()
        m.batch(out, [(0, entries, 168, 0, 0, 100, edits)])
        small = out["arms"]["w0_d10_c14"]
        primary = out["arms"][m.PRIMARY]
        self.assertEqual(
            (small["found"], small["denied"], small["cap_missed"]), (3, 6, 6)
        )
        self.assertEqual(
            (primary["found"], primary["denied"], primary["cap_missed"]), (9, 0, 0)
        )
        self.assertEqual((primary["requests"], primary["sent"]), (21, 20))
        self.assertEqual(out["arms"]["w0_d0_c14"]["found"], 14)

    def test_unlimited_does_not_call_censored_misses_exhaustion(self):
        out = m.blank()
        m.batch(out, [(167, [(0, 3550, 3550, 3600)], 1, 0, 1, 100, [(3550, 101, 100)])])
        for key in (m.PRIMARY, "w0_d10_call"):
            row = out["arms"][key]
            self.assertEqual((row["found"], row["cap_missed"]), (0, 0))
            self.assertEqual((row["censored_min"], row["censored_max"]), (1, 1))

    def test_active_catalog_filter_never_retunes_or_discards_a_detection(self):
        doc = m.read()
        for year in m.YEARS:
            all_rows = m.totals(doc, year)
            active = m.totals(doc, year, active=True)
            self.assertEqual(active["episodes"], all_rows["episodes"])
            for key, arm in all_rows["arms"].items():
                observed = active["arms"][key]
                cost = len(m.market.PERIODIC[key]) if key in m.market.PERIODIC else 1
                self.assertEqual(
                    arm["operations"] - observed["operations"],
                    cost * all_rows["silent"],
                )
                for metric in (
                    "within3h",
                    "both_within3h",
                    "both_bracketed3h",
                    "found",
                    "missed",
                ):
                    self.assertEqual(arm[metric], observed[metric])
                if key in m.SETTINGS:
                    self.assertEqual(
                        arm["missed"],
                        arm["expired_min"] + arm["censored_max"] + arm["cap_missed"],
                    )
                    self.assertEqual(
                        arm["missed"],
                        arm["expired_max"] + arm["censored_min"] + arm["cap_missed"],
                    )
        doc["panels"]["2015"]["active"]["arms"][m.PRIMARY]["denied"] += 1
        with self.assertRaises(ValueError):
            m.check(doc)
