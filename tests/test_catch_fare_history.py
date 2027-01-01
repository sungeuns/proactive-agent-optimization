"""Independent checks of anonymous Olist rank counts and encounter cutoffs."""

import copy
import json
import unittest
from fractions import Fraction

from optional import catch_fare_history as t


def product(name, price=100, fee=20, day=8, delivery=9):
    return t.Item(day, delivery, "seller", name, "SP", price, fee)


class FareHints(unittest.TestCase):
    def test_exact_threshold_and_price_preselection(self):
        rows = [
            product("a", fee=20),
            product("b", fee=21),
            product("c", price=121, fee=0),
        ]
        mask, absent, narrow, orders, limits = t.signature(rows, {}, 120)
        self.assertEqual((mask, absent, narrow), (1, 3, 3))
        self.assertEqual(orders[0], (0, 1))
        self.assertEqual(limits, (2, 2, 2, 2))

    def test_same_day_delivery_does_not_leak(self):
        old = product("old", day=1, delivery=8)
        new = product("new", day=4, delivery=9)
        records = t.profiles([old, new], [("same", [product("old"), product("new")])])
        target = next(row for row in records if row[:2] == ["same", "120"])
        self.assertEqual(target[3:5], [3, 3])
        earlier = old._replace(delivered=7)
        records = t.profiles(
            [earlier, new], [("same", [product("old"), product("new")])]
        )
        target = next(row for row in records if row[:2] == ["same", "120"])
        self.assertEqual(target[3:5], [2, 2])

    def test_narrowest_past_group_and_lower_median(self):
        r = product("a")
        levels = t.keys(r)
        hist = {levels[2]: [3, 6, 40], levels[0]: [4, 20, 21, 40], levels[1]: [2, 50]}
        self.assertEqual(
            t.estimates([r], hist, 120)[0], (103, 106, 104, 120, Fraction(1, 2))
        )
        del hist[levels[0]]
        self.assertEqual(t.estimates([r], hist, 120)[0][2:4], (102, 102))

    def test_equal_rate_ties_use_original_row(self):
        a, b = product("a", 119), product("b", 100)
        ranks = t.signature([a, b], {}, 120)[3]
        self.assertEqual(ranks[t.METHODS.index("rate")], (0, 1))
        self.assertEqual(ranks[t.METHODS.index("rate_price")], (1, 0))

    def test_one_extra_check_can_rescue_a_false_negative(self):
        a, b = product("a", 100, 21), product("b", 110, 5)
        history = {t.keys(a)[2]: [10], t.keys(b)[2]: [35]}
        row = ["same", "120", *t.signature([a, b], history, 120), 7]
        no = t.score([row], "minimum", hard=True)
        yes = t.score([row], "minimum", hard=True, rescue=1)
        self.assertEqual(
            (no["quotes"], no["first"], yes["quotes"], yes["first"]), (7, 0, 14, 7)
        )
        self.assertEqual(t.score([row], "minimum", 1, True, 1)["first"], 0)


class FareReplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = json.loads(t.FILE.read_bytes())
        cls.rows = t.select(cls.doc)

    def test_pinned_statistics(self):
        report = t.verify(self.doc)
        self.assertEqual(report["audit"]["lines"], 112650)
        self.assertEqual(report["first"]["unit"], 1022)
        self.assertEqual(report["hard"]["single_miss"], 330)
        self.assertEqual(
            t.score(self.rows, "regional_min", hard=True, rescue=1)["first"], 1063
        )
        self.assertEqual(t.score(self.rows, "unit", 2)["first"], 1091)
        self.assertEqual(
            t.score(t.select(self.doc, "120", ("single",)), "minimum", hard=True)[
                "single_miss"
            ],
            1144,
        )

    def test_malformed_rank_and_mutated_counter(self):
        doc = copy.deepcopy(self.doc)
        doc["evidence"]["profiles"][-1][-1] += 1
        with self.assertRaises(ValueError):
            t.verify(doc)
        ev = copy.deepcopy(self.doc["evidence"])
        row = next(r for r in ev["profiles"] if len(r[5][0]) >= 2)
        row[5][0][0] = row[5][0][1]
        with self.assertRaises(ValueError):
            t.validate(ev)

    def test_group_masks_never_expose_identifiers(self):
        def numeric(tree):
            return type(tree) is int or (type(tree) is list and all(map(numeric, tree)))

        for r in self.doc["evidence"]["profiles"]:
            self.assertTrue(numeric(r[2:]))
            self.assertIn(r[0], ("mixed", "single", "same"))
            self.assertIn(r[1], t.CAPS)

    def test_full_recall_and_first_hit_are_distinct(self):
        result = t.score(self.rows, "minimum", hard=True, rescue=2)
        self.assertEqual(result["first"], result["valid"])
        self.assertLess(result["found"], result["eligible"])

    def test_paired_differences_and_costs_reconcile(self):
        report = t.report(self.doc)
        self.assertEqual(
            report["versus_unit"]["regional_median"],
            {"improved": 6, "worse": 15, "equal": 2780},
        )
        self.assertEqual(report["groups"]["mixed_results"]["groups"], 297)
        self.assertEqual(report["groups"]["missing_sku_state"]["groups"], 2190)
        self.assertEqual(report["single"]["R100"]["regional_min"]["lost"], 314)
        for method, diff in report["versus_unit"].items():
            first = report["ranking"][method]["1"]
            self.assertEqual(first["groups"], sum(diff.values()))
            self.assertEqual(first["first"] - 1022, diff["improved"] - diff["worse"])
        for runs in report["rescued"].values():
            for attr in ("first", "quotes", "found", "available"):
                costs = [run[attr] for run in runs.values()]
                self.assertEqual(costs, sorted(costs))

    def test_independent_first_quote_counts(self):
        for scenario in t.CAPS:
            rows = t.select(self.doc, scenario)
            for index, k in enumerate(t.METHODS):
                for budget in (1, 2, None):
                    first = quotes = found = 0
                    for r in rows:
                        indices = r[5][index][:budget]
                        choices = [(r[2] // (2**i)) % 2 for i in indices]
                        first += r[-1] * int(1 in choices)
                        found += r[-1] * sum(choices)
                        quotes += r[-1] * ((choices + [1]).index(1) + int(1 in choices))
                    out = t.score(rows, k, budget)
                    self.assertEqual(
                        (first, quotes, found),
                        (out["first"], out["quotes"], out["found"]),
                    )
