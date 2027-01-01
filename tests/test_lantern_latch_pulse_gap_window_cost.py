import unittest
from itertools import pairwise, product

from optional import lantern_latch_pulse_gap_window_cost as wc


def simulate(edits):
    row = wc.blank()
    wc.week(row, edits, [(78, 82)] * 2, [80] * 2)
    return row


class WindowCost(unittest.TestCase):
    def test_integral_matches_dense_second_by_second(self):
        for path in product((79, 80, 90), repeat=6):
            raw = [90, *path, *([path[-1]] * 5)]
            times = [i for i in range(1, 7) if raw[i] != raw[i - 1]]
            values = [90, *[raw[i] for i in times]]
            for step in (1, 2, 3, 5):
                row = dict.fromkeys(wc.COST, 0)
                wc.merchant(row, step, {0: (times, values)}, [80])
                public = [raw[t - t % step] for t in range(11)]
                diff = [a - b for a, b in zip(public, raw)]
                self.assertEqual(row["higher"], sum(d > 0 for d in diff))
                self.assertEqual(row["lower"], sum(d < 0 for d in diff))
                self.assertEqual(row["higher_amount"], sum(max(0, d) for d in diff))
                self.assertEqual(row["lower_amount"], sum(max(0, -d) for d in diff))
                self.assertEqual(
                    row["blocked"], sum(b <= 80 < a for a, b in zip(public, raw))
                )
                self.assertEqual(
                    row["extended"], sum(a <= 80 < b for a, b in zip(public, raw))
                )
                self.assertEqual(
                    row["changes"], sum(a != b for a, b in pairwise(public))
                )
                self.assertEqual(row["delay"], sum((-t) % step for t in times))

    def test_dispatches_and_collapsed_deals(self):
        row = simulate(
            [
                (1, 0, 90, 80),
                (2, 1, 90, 80),
                (4, 0, 80, 90),
                (5, 0, 90, 80),
                (6, 0, 80, 90),
                (7, 0, 90, 80),
            ]
        )
        g = row["grids"]["5"]
        self.assertEqual((g["erased"], g["merged"], g["retained"]), (1, 1, 2))
        self.assertEqual(
            (g["replaced"], g["unchanged"], g["changes"], g["dispatches"]), (3, 1, 2, 1)
        )
        self.assertEqual(g["arms"]["hourly"]["merged"], 1)
        self.assertEqual((g["blocked"], g["extended"]), (6, 1))

    def test_hourly_alias_and_partial_second(self):
        row = simulate([(1, 0, 90, 80)])
        g = row["grids"]["1"]["arms"]["hourly"]
        self.assertEqual(
            (g["aligned"], g["long"], g["short"], g["short_500"]), (1, 0, 1, 0)
        )
        self.assertEqual(row["grids"]["3600"]["arms"]["hourly"]["pending"], 1)
        r = wc.blank()["grids"]["5"]
        wc.score(
            r, 5, {0: ([1], [90, 80])}, [(0, 1, 20)], {"hourly": {0: (6, 80)}}, [80]
        )
        self.assertEqual(
            (r["arms"]["hourly"]["long"], r["arms"]["hourly"]["long_500"]), (1, 0)
        )

    def test_week_close_and_price_change(self):
        row = simulate([(1, 0, 90, 80), (1799, 0, 80, 79), (wc.WEEK, 1, 90, 79)])
        hourly = row["grids"]["3600"]["arms"]["hourly"]
        self.assertEqual((hourly["close"], hourly["same"], hourly["short"]), (1, 1, 0))
        r = wc.blank()["grids"]["10"]
        wc.score(
            r,
            10,
            {0: ([1, 11], [90, 80, 79])},
            [(0, 1, 40)],
            {"hourly": {0: (13, 79)}},
            [80],
        )
        self.assertEqual(r["arms"]["hourly"]["different"], 1)
        self.assertEqual(r["arms"]["hourly"]["same"], 0)

    def test_offline_pin_and_aggregation(self):
        doc = wc.read()
        for size, panel in product(wc.SIZES, (wc.MAIN, wc.EXTRA)):
            r = wc.totals(doc, size, panel)
            self.assertEqual(r["grids"]["1"]["changes"], r["edits"])
            for step, g in r["grids"].items():
                self.assertLess(g["max_delay"], int(step))
                self.assertEqual(
                    g["erased"] + g["merged"] + g["retained"], r["episodes"]
                )
