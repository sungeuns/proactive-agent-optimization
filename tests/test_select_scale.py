"""Offline fee group limits, independent cache arithmetic and aggregate integrity."""

import json
import unittest
from copy import deepcopy
from datetime import datetime
from itertools import combinations_with_replacement, product

from optional import select_scale as s


def order(fee, *, shop="x", sku="a", price=100, stamp="2018-01-02T12:00"):
    return s.history.Sale(
        (shop, sku), datetime.fromisoformat(stamp), price, fee, price + fee
    )


class SharingBounds(unittest.TestCase):
    def test_page_formula_matches_exhaustive_assignments(self):
        for length in range(1, 6):
            for labels in combinations_with_replacement("abc", length):
                rows = list(zip(labels, range(length), strict=True))
                for width in (1, 2, 3):

                    def possible(k, width=width, labels=labels):
                        for assignment in product(range(k), repeat=len(labels)):
                            if max(assignment.count(i) for i in assignment) > width:
                                continue
                            if len(set(zip(assignment, labels, strict=True))) == len(
                                labels
                            ):
                                return True
                        return False

                    optimum = next(n for n in range(1, length + 1) if possible(n))
                    self.assertEqual(s.min_pages(rows, width), optimum)

    def test_mixed_members_count_opposite_errors_and_no_private_sharing(self):
        sales = [order(v) for v in (10, 20, 21, 22, 23)]
        data = s.aggregate(sales, "day")
        self.assertEqual(
            (data["orders"], data["price_rows"], data["pages10"]), (5, 1, 1)
        )
        row = data["caps_pct"]["20"]
        self.assertEqual(
            (
                row["eligible"],
                row["mixed"],
                row["excess"],
                row["missed_if_strict"],
                row["least_mistakes"],
            ),
            (2, 1, 3, 2, 2),
        )
        self.assertEqual(row["http"]["common"], row["http"]["panel"])
        self.assertEqual(row["http"]["perfect"], 9)

    def test_merchant_time_and_own_price_versions_stay_distinct(self):
        sales = [
            order(10),
            order(20, shop="b"),
            order(20, sku="b"),
            order(10, price=101),
            order(30, stamp="2018-01-02T13:00"),
            order(20, stamp="2018-01-03T12:00"),
        ]
        for period, rows, pages in (
            ("hour", 6, 5),
            ("day", 5, 4),
            ("week", 4, 3),
            ("month", 4, 3),
        ):
            v = s.aggregate(sales, period)
            self.assertEqual((v["price_rows"], v["pages10"]), (rows, pages))
        self.assertEqual(s.aggregate(sales, "day")["caps_pct"]["20"]["mixed"], 1)

    def test_tenfold_integer_boundary_includes_equality(self):
        # 380 agents, one common fetch per 10, 11 eligible.
        x = s.bound(380, 11, 0, 38)
        self.assertEqual(x["max_public_for_10x"], 38)
        self.assertEqual(x["panel"], 10 * x["common"])
        for params in ((380, 12, 0, 38), (380, 11, 1, 38), (380, 11, 0, 39)):
            y = s.bound(*params)
            self.assertLess(y["panel"], 10 * y["common"])
        self.assertIsNone(s.bound(380, 21, 0, 1)["max_public_for_10x"])
        for params in ((0, 0, 0, 0), (3, 1, 3, 1), (3, False, 0, 1), (3, 0, 1, 2)):
            with self.assertRaises(ValueError):
                s.bound(*params)

    def test_shared_origin_and_delivered_bytes_break_even_at_different_counts(self):
        cost = s.packing_costs(s.source("packing-select"), s.source("packing-fields"))
        self.assertEqual(cost["bare"] + cost["ordinary"], 30030)
        self.assertEqual(cost["bare"] + cost["select"], 35935)
        self.assertEqual(cost["saved"], 2547)
        for k in range(101):
            r = s.transport(cost, 100, k)
            baseline = r["private"]
            self.assertEqual(baseline["client_bytes"], 35935 * k + 30030 * (100 - k))
            self.assertEqual(baseline["client_http"] - baseline["origin_http"], 396)
            self.assertEqual(
                r["one_public"]["client_bytes"] < baseline["client_bytes"], k >= 17
            )
            self.assertEqual(
                r["two_variants"]["origin_bytes"] < baseline["origin_bytes"], k >= 3
            )
            self.assertEqual(
                r["two_variants"]["private_http"], baseline["private_http"] - 2 * k
            )
        r = s.transport(cost, 1, 1)
        self.assertEqual(r["two_variants"], r["one_public"])
        for method in r.values():
            self.assertEqual(method["origin_bytes"], method["client_bytes"])

    def test_same_accuracy_control_changes_the_tenfold_conclusion(self):
        t = s.source("parcel-history-rank")["panels"]["quarter"]["cap"]["plus10"]
        q = s.triads(t)
        self.assertEqual(q["prior_best_lower_miss"], [1462, 24, 302])
        self.assertEqual(sum(q["prior_best_lower_miss"]), q["eligible"])
        small = q["origin_http_by_fanout"]["6"]
        large = q["origin_http_by_fanout"]["12"]
        self.assertLess(small["sequential"], 10 * small["perfect"])
        self.assertGreater(large["sequential"], 10 * large["perfect"])
        self.assertLess(large["personal"], 10 * large["perfect"])

    def test_replay_and_period_counterexample(self):
        data = json.loads(s.REPORT.read_bytes())
        s.verify(data)
        cells = data["same_seller_orders"]
        for key, tenfold in (
            ("month", True),
            ("month_earlier", True),
            ("month_2018", False),
            ("week", False),
        ):
            v = cells[key]["caps_pct"]["0"]["http"]
            self.assertEqual(v["panel"] >= 10 * v["common"], tenfold)
        for section in ("same_seller_orders", "woo_four_cases", "same_seller_triples"):
            bad = deepcopy(data)
            bad[section]["unobserved"] = 1
            with self.assertRaises(ValueError):
                s.verify(bad)
