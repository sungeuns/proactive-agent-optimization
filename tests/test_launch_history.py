"""No raw input or network required."""

import json
import unittest
from collections import Counter
from datetime import date
from itertools import groupby

from optional import launch_history as lab


class LaunchHistory(unittest.TestCase):
    def test_ahead_by_store_start_and_item_only(self):
        def day(n):
            return date(2026, 10, n)

        first = ("A", 1, day(4))
        second = ("A", 2, day(4))
        absent = ("B", 1, day(4))
        snapshots = [
            (day(1), {"A", "B"}, [(first, 20, "item"), (second, 5, "item")]),
            (day(3), {"A", "B"}, [(second, 11, "item"), (absent, 99, "item")]),
            (
                day(5),
                {"A"},
                [
                    (second, 10, "item"),
                    (first, 20, "item"),
                    (("A", 3, day(5)), 20, "promotion"),
                ],
            ),
        ]
        pair = lab.forecasts(snapshots)[1]
        self.assertEqual((pair["stores"], pair["latest"], pair["observed"]), (1, 1, 2))
        self.assertEqual(
            (pair["matched"], pair["ever_matched"], pair["price_matched"]), (1, 2, 0)
        )
        self.assertEqual(lab.forecasts(snapshots, True)[1]["observed"], 3)

    def test_no_future_enrolment_and_deeper_offer(self):
        source = {
            10: [(1, 100, 100), (12, 81, 100), (15, 80, 100)],
            20: [(1, 100, 100), (15, 50, 100), (20, 100, 100), (25, 25, 100)],
            30: [(1, 90, 100), (15, 50, 100)],
            40: [(10, 100, 100), (15, 10, 100)],
            50: [(1, 100, 100), (12, 0, 100), (10 + lab.WEEK, 50, 100)],
            60: [(1, 100, 100), (13, 110, 125)],
        }
        data = lab.cohort(source, 10, 80)
        ids, _, _, starts, first, _, cuts = data
        self.assertEqual(ids, [10, 20, 50, 60])
        self.assertEqual(first, {10: 15, 20: 15})
        self.assertEqual(starts, [(12, 10), (13, 60), (15, 20), (25, 20)])
        self.assertEqual(cuts, 3)
        self.assertEqual(lab.dispatch(starts, first, 2)["hits"], 1)
        self.assertEqual(lab.small(10, [12, 13, 15, 20, 25], data, 2)["hits"], 2)
        self.assertEqual(lab.cohort(source, 10, 50)[4], {20: 15})

    def test_ttl_and_sheet_cutoff(self):
        rows = [(0, 1), (86399, 2), (86400, 3)]
        self.assertEqual(lab.forecast(0, rows, 1, 24, False), (2, rows[:2]))
        self.assertEqual(lab.forecast(0, rows, 1, 24, True), (8, rows))
        self.assertEqual(
            lab.forecast(0, rows, 1, 24, True, True), (7, [rows[0], rows[2]])
        )
        self.assertEqual(lab.forecast(0, [], 1, 6), (28, []))
        boundary = len("[[0,[1]],[86399,[2]]]\n")
        self.assertEqual(lab.byte_sheet(rows, {}, budget=boundary)["prices"], 2)
        self.assertEqual(lab.byte_sheet(rows, {}, budget=boundary - 1)["prices"], 1)

    def test_page_cost_and_tie_order(self):
        values = [(1, 100), (1, 101), (1, 102), (2, 101)]
        first = {102: 1, 101: 2}
        self.assertEqual(
            lab.dispatch(values, first, 2, limit=1, empty=3),
            {"reads": 3, "hits": 1, "prices": 3},
        )
        self.assertEqual(
            lab.dispatch(values, first, 2), {"reads": 3, "hits": 2, "prices": 4}
        )
        for width in (1, 2, 4):
            for cap in (1, 2, 3):
                selected = []
                reads = 0
                for _, group in groupby(values, lambda x: x[0]):
                    entries = list(group)
                    for offset in range(0, min(len(entries), cap * width), width):
                        selected.extend(entries[offset : offset + width])
                        reads += 1
                actual = lab.dispatch(values, first, width, limit=cap)
                self.assertEqual(actual["reads"], reads)
                self.assertEqual(
                    actual["hits"],
                    len(set(selected) & {(t, i) for i, t in first.items()}),
                )

    def test_public_clock_before_price_window(self):
        when = 90 * 3600
        table = {
            1: [(-1, 200, 200), (when - 1, 150, 200)],
            2: [(-1, 200, 200), (when + 1, 150, 200)],
        }
        data = lab.cohort(table, 0, 80)
        clock = lab.shop_clock(0, [when - 1, when + 1], data)["thursday"]
        self.assertEqual(clock["observed"], lab.raw.stamp(when + 1))
        self.assertEqual(clock["hits"], 1)
        self.assertEqual(clock["discount_rows"], 1)

    def test_panel_cost_and_equal_week_weighting(self):
        data = json.loads(lab.OUT.read_text())
        weeks = list(data["weeks"]["80"].values())
        self.assertEqual(sum(w["controls"]["thursday"]["hits"] for w in weeks), 99000)
        self.assertEqual(weeks[1]["controls"]["black_friday"]["hits"], 1420)
        self.assertEqual(weeks[-1]["controls"]["winter"]["hits"], 91809)
        self.assertEqual(weeks[-1]["peak_rows"], 95142)
        self.assertEqual(weeks[-1]["by_rows"]["100"]["week_60"]["hits"], 7938)
        ratios = []
        for row in weeks:
            r = row["by_rows"]["100"]
            ratios.append(
                r["full"]["reads"] / (r["week"]["calendar"] + r["week"]["reads"])
            )
        self.assertEqual(sum(v >= 100 for v in ratios), 4)
        for size in (1, 10, 100):
            groups = [row["panels"][str(size)] for row in weeks]
            polls = sum(r["poll"] for r in groups)
            prices = sum(r["price_gets"] for r in groups)
            for ttl, expected in (
                (168, {1: 17.21, 10: 12.20, 100: 4.98}),
                (24, {1: 2.82, 10: 2.65, 100: 2.01}),
                (6, {1: 0.72, 10: 0.71, 100: 0.65}),
            ):
                paid = prices + sum(r[f"calendar_{ttl}"] for r in groups)
                self.assertEqual(round(polls / paid, 2), expected[size])

    def test_report_and_sums(self):
        data = json.loads(lab.OUT.read_text())
        lab.check(data)
        branches = Counter()
        for row in data["direct"]:
            for k in (
                "latest",
                "observed",
                "matched",
                "ever",
                "ever_matched",
                "price_matched",
            ):
                branches[k] += row[k]
        self.assertEqual(
            dict(branches),
            {
                "latest": 128,
                "observed": 475,
                "matched": 99,
                "ever": 138,
                "ever_matched": 107,
                "price_matched": 95,
            },
        )
        sample = list(data["weeks"]["80"].values())
        self.assertEqual(sum(r["first"] for r in sample), 138387)
        self.assertEqual(sum(r["compact"]["hits"] for r in sample), 2669)
        self.assertEqual(sum(r["panels"]["1"]["poll"] for r in sample), 16427798)
        self.assertEqual(sum(r["panels"]["100"]["poll"] for r in sample), 164335)
        self.assertEqual(sum(r["panels"]["100"]["price_gets"] for r in sample), 24914)
        cells = [r["by_rows"]["100"] for r in sample]
        self.assertEqual(sum(r["week"]["hits"] for r in cells), 138207)
        self.assertEqual(
            sum(r["week"]["reads"] + r["week"]["calendar"] for r in cells), 2943
        )
        self.assertEqual(sum(r["discount_changes"]["reads"] for r in cells), 1512)
        cells[0]["week"]["calendar"] -= 1
        with self.assertRaises(ValueError):
            lab.check(data)
