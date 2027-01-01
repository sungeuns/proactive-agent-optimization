"""Spot price transformations and public archive-free replay checks."""

import unittest
from copy import deepcopy
from unittest.mock import patch

from optional import lantern_latch_pulse_gap_window_pair_market as market


class Market(unittest.TestCase):
    def test_all_public_thresholds_include_exact_decimal_ties(self):
        for opening in (1000, 99999, 1000000, 3492900):
            for cap in range(1978, 1983):
                threshold = cap * opening // 2000
                for price in (threshold - 1, threshold, threshold + 1):
                    self.assertEqual(
                        market.units(price, opening) <= cap,
                        price * 2000 <= opening * cap,
                    )
        self.assertEqual(market.units(990000, 1000000), 1980)
        self.assertEqual(market.units(990001, 1000000), 1981)

    def test_in_bin_pending_revision_blocks_old_commitment(self):
        def summarize(last):
            support = dict.fromkeys(market.SUPPORT, 0)
            prices = [([0, 1, 2705], [1000000, 990000, last])]
            changes = market.changes(prices, 0, support)
            self.assertEqual(support["entries"], 1)
            row = market.pair.blank()
            market.pair.week(row, changes, [2000], [2000], "synthetic", 0, 0)
            self.assertEqual(row["target"], 1)
            return row["strict"], changes

        self.assertEqual(summarize(990000), (1, [(1, 0, 2000, 1980)]))
        # Next price is lower but still in bin 1980. At publication (2706s)
        # that pending revision at 2710s leaves <4.63s of committed time.
        self.assertEqual(
            summarize(989999), (0, [(1, 0, 2000, 1980), (2705, 0, 1980, 1980)])
        )

    def test_week_boundary_and_fresh_anchor(self):
        w = market.WEEK
        group = [
            ([0, w, w + 1, w + 2, w + 3], [1000000, 990000, 990000, 980101, 980100])
        ]
        data = dict.fromkeys(market.SUPPORT, 0)
        self.assertEqual(market.changes(group, 0, data), [(w, 0, 2000, 1980)])
        self.assertEqual(
            market.changes(group, 1, data), [(2, 0, 2000, 1981), (3, 0, 1981, 1980)]
        )
        self.assertEqual((data["entries"], data["changes"]), (2, 3))

    def test_source_filter_includes_flat_series_and_rejects_conflicts(self):
        counts = dict.fromkeys(market.SUPPORT, 0)
        quotes = {"a": {50: 10}, "b": {0: 20}, "c": {0: 1}, "d": {500: 2, 0: 1}}
        self.assertEqual(
            list(market.eligible(quotes, {"c"}, counts)),
            [([0], [20]), ([0, 500], [1, 2])],
        )
        self.assertEqual((counts["enrolled"], counts["no_open"]), (2, 1))

    def test_hourly_filtered_cost_no_double_count_close(self):
        edits = [
            (1, 0, 2000, 1982),
            (1800, 2, 2000, 1981),
            (1801, 2, 1981, 1980),
            (1801, 10, 2000, 1985),
            (market.WEEK, 15, 1990, 1978),
        ]
        self.assertEqual(market.selective(edits, 20), 169 + 20 + 10 * 2)


class Recorded(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.object(market, "archive", side_effect=AssertionError):
            cls.doc = market.read()
            cls.r = market.totals(cls.doc)

    def test_monthly_and_pooled_controls(self):
        self.assertEqual((self.r["changes"], self.r["same_bin"]), (2720402, 98385))
        self.assertEqual((self.r["entries"], self.r["target"]), (77903, 77903))
        self.assertEqual((self.r["enrolled"], self.r["item_weeks"]), (28019, 112076))
        self.assertEqual(self.r["hourly"], (112076 + 1128) * 169)
        for month, target, hits in zip(
            market.MONTHS,
            (15658, 9075, 24275, 28895),
            (15161, 8778, 23551, 27993),
            strict=True,
        ):
            row = market.totals(self.doc, [month])
            recent = row["gaps"]["360"]["independent"]["arms"]["recent"]
            self.assertEqual((row["target"], recent["strict"]), (target, hits))
            self.assertTrue(recent["hourly_95"])
            self.assertEqual(recent["hourly_10x"], month == "2024-05")

    def test_independence_and_cost_limits(self):
        scenarios = self.r["gaps"]["360"]
        self.assertEqual(scenarios["single"]["arms"], scenarios["same"]["arms"])
        self.assertEqual(
            [scenarios[k]["arms"]["recent"]["strict"] for k in market.pair.KINDS],
            [66004, 66004, 75483, 70710, 77728],
        )
        d = scenarios["independent"]
        self.assertEqual(d["arms"]["price"]["strict"], 56820)
        history = d["arms"]["recent"]
        self.assertEqual((history["gained"], history["lost"]), (9484, 5))
        self.assertEqual(
            d["costs"]["coord"],
            self.r["base"]
            + self.r["writes"]
            + d["checks"]
            + 2 * d["fresh"]
            + history["attempts"],
        )
        self.assertEqual(d["costs"]["coord"], 2133386)
        self.assertFalse(history["hourly_10x"])
        self.assertLess(self.r["selective"], d["costs"]["coord"])
        self.assertTrue(scenarios["complement"]["arms"]["recent"]["hourly_10x"])
        self.assertTrue(
            self.r["gaps"]["120"]["independent"]["arms"]["recent"]["hourly_10x"]
        )

    def test_tamper(self):
        for key in ("enrolled", "conflict", "entries"):
            doc = deepcopy(self.doc)
            doc["support"]["2024-06"][key] = 0 if key != "conflict" else 12
            with self.assertRaises(ValueError):
                market.check(doc)
        doc = deepcopy(self.doc)
        doc["panels"]["spot"]["2024-07"]["gaps"]["360"]["independent"]["arms"][
            "recent"
        ]["backup"] += 1
        with self.assertRaises(ValueError):
            market.check(doc)
