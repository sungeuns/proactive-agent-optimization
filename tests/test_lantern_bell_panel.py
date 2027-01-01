"""Check public and revealing refresh patterns independent of the replay archive."""

import unittest
from collections import Counter, defaultdict
from fractions import Fraction
from itertools import combinations

from optional import lantern_bell_panel as b


def price(n=90, fee=10):
    return n, fee, False, False


def run(week, stride=1):
    by_day = defaultdict(Counter)
    gaps = Counter()
    slots = b.movements(week, by_day, gaps)
    row = b.schedule(week, slots, stride)
    return b.costs([[*row, 1]], stride), by_day, gaps


class BellPanelTest(unittest.TestCase):
    def test_exact_combinations(self):
        weights = (0, 0, 0, 1, 1, 2, 3, 4)
        hist = tuple(weights.count(i) for i in range(5))
        for k in range(1, 9):
            trials = [sum(chosen) for chosen in combinations(weights, k)]
            self.assertEqual(min(trials), b.extent(hist, k))
            self.assertEqual(max(trials), b.extent(hist, k, True))
            for cap in range(-1, max(trials) + 1):
                exact = Fraction(sum(total <= cap for total in trials), len(trials))
                self.assertEqual(exact, b.chance(hist, k, cap))

    def test_same_reappearance_and_group_cost(self):
        base = {n: price() for n in range(20)}
        missing = {k: v for k, v in base.items() if k not in {1, 17}}
        costs, by_day, gaps = run([base, missing, base, base, base, base, base])
        self.assertEqual(gaps, {(1, "return_equal"): 2})
        self.assertEqual(by_day[1]["removed"], 2)
        self.assertEqual(costs["20"]["group4"]["details"], 8)
        self.assertEqual(costs["20"]["group16"]["details"], 20)
        self.assertEqual(costs["20"]["pages4"]["details"], 2)
        self.assertEqual(costs["20"]["pages4"]["requests"], 7)
        self.assertEqual(costs["20"]["per_item"]["requests"], 8)
        self.assertEqual(costs["1"]["targeted"]["requests"], 6.1)
        self.assertEqual(costs["1"]["targeted"]["weeks_identifying_any_item"], 0.1)
        for policy in (
            "list_only",
            "per_item",
            "pages4",
            "pages16",
            "group4",
            "group16",
            "all_changes",
        ):
            self.assertEqual(
                costs["1"][policy]["requests"], costs["20"][policy]["requests"]
            )

    def test_intra_gap_events(self):
        base = {1: price(), 2: price()}
        revised = {1: price(fee=0), 2: price()}
        week = [base, revised, base, base, revised, base, revised]
        self.assertEqual(b.first_window(week)["first"], 1)
        self.assertEqual(b.first_window(week)["found_3"], 0)
        self.assertEqual(b.first_window(week)["found_6"], 0)
        self.assertEqual(run(week, 3)[0]["all"]["per_item"]["details"], 1)
        self.assertEqual(run(week, 1)[0]["all"]["per_item"]["details"], 5)

    def test_boundaries_and_flag_precedence(self):
        base = price()
        self.assertEqual(b.classify(base, price(80, 0)), "both")
        self.assertEqual(b.classify(base, price(80, 0)[:3] + (True,)), "flags")
        self.assertEqual(b.classify(base, price(90, 0)), "shipping")
        self.assertEqual(b.classify(base, price(91)), "price")
        self.assertEqual(b.first_window([{1: base}] + [{1: price(85)}] * 6)["first"], 1)

    def test_one_snapshot_minimum(self):
        base = {n: price() for n in range(20)}
        costs = run([base] * 7)[0]
        self.assertEqual(costs["5"]["list_only"]["tenfold_weeks"], 0)
        self.assertEqual(costs["10"]["per_item"]["tenfold_weeks"], 1)
        self.assertEqual(costs["10"]["per_item"]["tenfold_with_registration"], 0)
        self.assertEqual(costs["20"]["all_changes"]["tenfold_with_registration"], 1)

    def test_archive(self):
        doc = b.verify()
        for run_id, weeks, removed, changed in [
            ("1", 2760, 99321, 9535),
            ("2", 350, 11110, 1126),
        ]:
            d = doc["results"][run_id]
            report = d["costs"]["1"]["20"]
            self.assertEqual(report["base"]["weeks"], weeks)
            self.assertEqual(report["all_changes"]["tenfold_weeks"], weeks)
            self.assertEqual(d["events"]["removed"], removed)
            self.assertEqual(d["events"]["return_changed"], changed)

    def test_no_missing_product_treated_as_still_visible(self):
        first = {1: price(), 2: price()}
        second = {1: price(), 3: price()}
        week = [first, second, second, second, second, second, second]
        costs, days, _ = run(week)
        self.assertEqual(days[1]["first"], 1)
        self.assertEqual(days[1]["removed"], 1)
        self.assertEqual(costs["all"]["targeted"]["details"], 0)
        self.assertEqual(costs["all"]["per_item"]["details"], 1)
