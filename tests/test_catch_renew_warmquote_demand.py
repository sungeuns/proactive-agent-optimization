"""Independent arithmetic and synthetic counterexamples for demand overlap."""

import unittest
from collections import Counter
from copy import deepcopy
from itertools import product

from optional import catch_renew_warmquote_demand as demand


class WarmQuoteDemand(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data, cls.extra = demand.frozen()
        cls.stats = demand.analyze(cls.data, cls.extra)

    def test_totals_match_each_week(self):
        self.assertEqual(self.stats["stats"]["evaluate"], 8250)
        for kind, totals in self.extra["weekly_totals"].items():
            for width, weekly in totals.items():
                self.assertEqual(len(weekly), 22)
                self.assertTrue(
                    all(
                        set(r) == {"period", "requests", "groups", "private"}
                        for r in weekly
                    )
                )
                self.assertEqual(sum(r["private"] for r in weekly), 0)
                histogram = self.data["groups"][kind][width]["histogram"]
                self.assertEqual(
                    sum(r["groups"] for r in weekly), sum(k for n, k in histogram)
                )
                self.assertEqual(
                    sum(r["requests"] for r in weekly), sum(k * n for n, k in histogram)
                )
                self.assertEqual(
                    [w["requests"] for w in weekly],
                    [w["requests"] for w in totals["day"]],
                )
            for index in range(22):
                counts = [
                    totals[k][index]["groups"]
                    for k in ("minute", "hour", "day", "week")
                ]
                self.assertEqual(counts, sorted(counts, reverse=True))
        self.assertEqual(sum(w["groups"] for w in self.data["weekly"]), 8233)
        self.assertEqual(sum(w["groups"] for w in self.data["weekly_item"]), 99522)
        self.assertAlmostEqual(
            self.stats["costs"]["week"]["item_per_basket"], 99522 / 8233, 6
        )
        self.assertAlmostEqual(
            self.stats["costs"]["week"]["item_per_order"], 99522 / 8250, 6
        )

    def test_invoice_filtering_and_aggregation(self):
        def make(invoice, sku, qty, price, minute):
            return (
                invoice,
                sku,
                str(qty),
                str((demand.ORIGIN + minute) / 1440),
                str(price),
                "United Kingdom",
            )

        source = [
            make("100000", "00001", 1, 1, -1),
            make("100001", "00002", 1, 2, 0),
            make("100001", "00002", 1, 3, 1),
            make("100001", "00001", 1, 1, 1),
            make("100002", "00001", 2, 1, 3),
            make("100002", "post", 2, 1, 3),
            make("C100003", "00001", 5, 1, 6),
            make("100004", "00001", 0, 1, 6),
            make("100005", "00001", 1, 0, 6),
            make("100006", "00003", 2, 1, demand.LENGTH),
        ]
        orders, ranks, stats = demand.invoices(source)
        self.assertEqual(ranks, {"00001": 0})
        self.assertEqual(stats["different_minutes"], 1)
        self.assertEqual(orders, [(1, {"00001": (1, 1000000), "00002": (2, 5000000)})])
        self.assertEqual(
            list(demand.requests(orders, ranks, "basket")),
            list(demand.requests(orders, ranks, "only21")),
        )

    def test_quantity_and_price_are_not_interchangeable(self):
        rows = [
            (0, {"A": (2, 180), "B": (1, 10)}),
            (1, {"B": (1, 10), "A": (2, 200)}),
            (2, {"B": (1, 10), "A": (2, 200)}),
            (3, {"A": (1, 90), "B": (1, 10)}),
        ]

        def results(kind):
            return demand.group(demand.requests(rows, {}, kind), 60)[0]

        exact = results("basket")
        self.assertEqual((exact["groups"], exact["price_groups"]), (2, 3))
        self.assertEqual((exact["first_wrong"], exact["best_wrong"]), (2, 1))
        self.assertEqual(results("item")["groups"], 3)
        self.assertEqual(results("sku")["groups"], 2)
        self.assertEqual(results("sku")["first_wrong"], 2)
        self.assertAlmostEqual(
            demand.estimate(exact)["expected_tenth"], 0.4 / (0.1 + 1 - 0.9**3), 6
        )

    def test_small_independent_time_groups(self):
        rows = [
            (0, "A", 1),
            (0, "A", 2),
            (1, "B", 1),
            (59, "B", 1),
            (60, "B", 2),
            (359, "B", 2),
        ]
        for width in (1, 5, 60, 360):
            cell, _ = demand.group(rows, width)
            count = Counter((t // width, k) for t, k, _ in rows)
            self.assertEqual(cell["groups"], len(count))
            self.assertEqual(dict(cell["histogram"]), Counter(count.values()))
            self.assertEqual(
                cell["price_groups"], len({(t // width, k, v) for t, k, v in rows})
            )

    def test_all_hindsight_selections_bounded(self):
        options = [
            ["a"],
            ["b"],
            ["c"],
            ["a", "b"],
            ["a", "c"],
            ["b", "c"],
            ["a", "b", "c"],
        ]
        for choices in product(options, repeat=4):
            stats = demand.best_case([(0, x) for x in choices], 60)
            optimum = min(len(set(picks)) for picks in product(*choices))
            self.assertLessEqual(stats["lower_groups"], optimum)
            self.assertLessEqual(optimum, stats["hindsight_groups"])
            self.assertEqual(
                stats["maximum"], max(sum(k in x for x in choices) for k in "abc")
            )

    def test_observed_extremes(self):
        rows = self.stats["overlap"]
        self.assertEqual(rows["basket"]["minute"]["groups"], 8250)
        self.assertEqual(rows["basket"]["all"]["peak"], 8)
        self.assertEqual(rows["only21"]["all"]["groups"], 10)
        self.assertEqual(rows["item"]["week"]["first_wrong"], 1891)
        self.assertEqual(rows["sku"]["week"]["first_wrong"], 17382)
        self.assertEqual(self.extra["combinations"], 421222)
        self.assertEqual(self.extra["pairs"]["week"]["maximum"], 5)
        self.assertEqual(self.extra["pairs"]["week"]["lower_groups"], 1978)
        for width in demand.WINDOWS:
            self.assertEqual(self.extra["pairs"][width]["possible_128"], 0)

    def test_inconsistent_statistics_fail(self):
        bad = deepcopy(self.data)
        bad["groups"]["item"]["minute"]["histogram"][0][1] += 1
        with self.assertRaises(ValueError):
            demand.analyze(bad, self.extra)
        bad = deepcopy(self.extra)
        bad["weekly_totals"]["basket"]["day"][0]["private"] = 1
        with self.assertRaises(ValueError):
            demand.analyze(self.data, bad)
