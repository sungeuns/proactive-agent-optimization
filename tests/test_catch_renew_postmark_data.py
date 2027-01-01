"""Offline checks of the French post-signup price replay."""

import unittest
from collections import Counter
from itertools import pairwise, product
from xml.etree import ElementTree

from optional import catch_renew_postmark_data as p


class PostmarkData(unittest.TestCase):
    def test_year_boundaries_and_clock_changes(self):
        for year in p.ARCHIVES:
            left, right, transitions = p.bounds(year)
            days = p.calendar(year)
            self.assertEqual(days[0], left + 14 * p.DAY)
            self.assertEqual(days[-1], right - 2 * p.DAY)
            self.assertEqual(len(days), 319 if year == "2024" else 318)
            for t in transitions:
                self.assertNotIn(t - p.DAY, days)
                self.assertNotIn(t + 14 * p.DAY, days)
                self.assertIn(t + 15 * p.DAY, days)
        for year in p.fuel.ARCHIVES:
            self.assertEqual(p.bounds(year), p.fuel.calendar(year))

    def test_cutoff_matches_count_of_higher_days(self):
        for h in product((1690, 1700, 1720), repeat=8):
            budget = h[0] - 20
            threshold = p.targets(h)
            if h[-1] <= budget or h[-2] <= budget:
                self.assertIsNone(threshold)
                continue
            for price in (1670, 1671, 1680, 1681, 1700, 1701):
                above = sum(x - price >= 20 for x in h[:-1])
                self.assertEqual(price <= threshold, price <= budget and above >= 5)

    def test_zero_stock_or_early_first_cut_ends_the_search(self):
        self.assertEqual(p.first([-100, 1800], [1700, 1680], 0, 1, 1680), ("first", 1))
        self.assertEqual(
            p.first([-100, 1799, 2000, 4000], [1700, 1680, 1710, 1660], 0, 1, 1680),
            ("unstable", None),
        )
        self.assertEqual(
            p.first([0, 3600, 3700], [1700, 1690, 1680], 0, 1, 1680), ("unstable", None)
        )
        self.assertEqual(
            p.first([0, 1, 4000, 8000], [1700, 0, 1710, 1670], 0, 1, 1680),
            ("interrupted", None),
        )
        self.assertEqual(
            p.first([0, p.DAY], [1700, 1670], 0, 1, 1680), ("no_cut", None)
        )

    def test_expiry_across_midnight_and_precise_ties(self):
        day = p.calendar("2025")[0]
        start = day + p.DAY - 10
        times, prices = [day - p.WEEK, start, start + 10], [1700, 1680, 1710]
        self.assertEqual(
            list(p.watches((times, times, prices), "2025", Counter())), [(1, 1680)]
        )
        self.assertEqual(p.score(times, prices, 1, 1680, 9), ("exact",))
        self.assertEqual(
            p.score(times, prices, 1, 1680, 10), ("over", "first_exit_over")
        )
        self.assertFalse(
            list(
                p.watches(
                    ([day - p.WEEK - 1, start], [day - p.WEEK - 1, start], prices[:2]),
                    "2025",
                    Counter(),
                )
            )
        )

    def test_same_price_refresh_and_dated_outage(self):
        station = ElementTree.fromstring("""
        <pdv>
          <prix id="1" nom="Gazole" maj="2025-03-01T01:00:00" valeur="1.68"/>
          <prix id="1" nom="Gazole" maj="2025-03-01T01:10:00" valeur="1.680"/>
          <rupture id="1" debut="2025-03-01T01:20:00" fin="2025-03-01T01:25:00"/>
          <prix id="1" nom="Gazole" maj="2025-03-01T01:21:00" valeur="1.68"/>
          <prix id="1" nom="Gazole" maj="2025-03-01T01:40:00" valeur="1.68"/>
        </pdv>""")
        updates, times, prices = p.fuel.trace(station, Counter())
        self.assertEqual(len(updates), 3)
        self.assertEqual(prices, [1680, 0, 1680])
        self.assertEqual(p.score(times, prices, 0, 1680, 1199), ("exact",))
        self.assertEqual(
            p.score(times, prices, 0, 1680, 1800), ("blocked", "first_exit_blocked")
        )
        self.assertEqual(
            p.score(times, prices, 0, 1680, 2400),
            ("reentered", "first_exit_blocked", "reentry_same"),
        )

    def test_independent_episode_oracle(self):
        times = [-120, 0, 10, 60, 300, 900, 3600]
        for path in product((0, 1650, 1680, 1700), repeat=5):
            prices = (1700, 1680, *path)
            if any(a == b for a, b in pairwise(prices)):
                continue
            for lag in (9, 10, 30, 60, 300, 900, 3599, 3600):
                seen = [x for t, x in zip(times, prices, strict=True) if 0 <= t <= lag]
                eligible = [0 < x <= 1680 for x in seen]
                if all(eligible):
                    expected = "exact" if len(set(seen)) == 1 else "repriced"
                elif eligible[-1]:
                    expected = "reentered"
                else:
                    expected = "over" if seen[-1] else "blocked"
                row = p.score(times, prices, 1, 1680, lag)
                self.assertEqual(row[0], expected)
                if not all(eligible):
                    self.assertEqual(
                        row[1],
                        "first_exit_over"
                        if seen[eligible.index(False)]
                        else "first_exit_blocked",
                    )
                self.assertEqual(
                    "back_same" in row, expected == "repriced" and seen[-1] == 1680
                )
                self.assertEqual(
                    "reentry_same" in row, expected == "reentered" and seen[-1] == 1680
                )

    def test_batch_strictly_after_signal_and_gap_bounds(self):
        self.assertEqual(p.batch_lag(0, 0), 610)
        self.assertEqual(p.batch_lag(-1, 0), 11)
        self.assertEqual(p.batch_lag(-300, 300), 610)
        self.assertEqual(p.batch_lag(299, 300), 11)
        counts = Counter()
        fixed = {str(lag): Counter() for lag in p.LAGS}
        batch = {str(k): Counter() for k in p.PHASES}
        p.measure([0, 60], [1680, 1700], 0, 1680, counts, fixed, batch)
        self.assertEqual(fixed["10"]["shortened"], 0)
        self.assertEqual(fixed["10"]["exact"], 1)
        self.assertEqual(fixed["60"]["exact"], 0)
        self.assertEqual(fixed["60"]["lengthened"], 1)
        self.assertEqual(fixed["300"]["lengthened"], 0)

    def test_offline_evidence_and_mutations(self):
        raw = p.FILE.read_bytes()
        obj = p.verify(raw)
        with self.assertRaises(ValueError):
            p.verify(raw + b" ")
        table = obj["years"]["2025"]
        table["fixed"]["900"]["exact"] += 1
        with self.assertRaises(ValueError):
            p.validate("2025", table)

    def test_annual_report_rows(self):
        doc = p.PLAN.with_name("catch-renew-postmark-data.ko.md").read_text()
        years = p.verify(p.FILE.read_bytes())["years"]
        totals = [0] * (len(p.LAGS) + 3)

        def check_row(label, values):
            self.assertIn(
                f"| {label} | " + " | ".join(f"{n:,}" for n in values) + " |", doc
            )

        for year, data in years.items():
            c = data["counts"]
            values = [
                c["above_budget"],
                c["first"],
                *[c["first"] - data["fixed"][str(t)]["exact"] for t in p.LAGS],
                data["fixed"]["3600"]["repriced"],
            ]
            check_row(year, values)
            totals = [x + y for x, y in zip(totals, values, strict=True)]
        check_row("합계", totals)
        for t in p.LAGS:
            counts = [
                sum(y["fixed"][str(t)][key] for y in years.values())
                for key in ("exact", "repriced", "reentered", "over", "blocked")
            ]
            self.assertEqual(sum(counts), totals[1])
            check_row(f"{t}초" if t < 60 else f"{t // 60}분", counts)
