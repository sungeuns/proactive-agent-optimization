import hashlib
import json
import math
import random
import unittest
from collections import Counter
from datetime import date

from optional import pool_interest as p


def forward(users, prices, signal, rate, days):
    """Direct day-by-day enumeration, independent of the backwards cost ledger."""
    active = {
        (owner, product): (group, first)
        for owner, (draw, group, items) in enumerate(users)
        if draw < rate
        for product, first, repeat, cart in items
        if {"any": True, "return": repeat, "cart": cart}[signal]
    }
    result = Counter(enrolled=len(active), people=len({u for u, _ in active}))
    for index, catalog in enumerate(prices[:days], 1):
        owners = Counter(u for u, _ in active)
        products = Counter(item for _, item in active)
        result["agent"] += sum(math.ceil(n / 100) for n in owners.values())
        result["product"] += len(products)
        result["segmented"] += len(
            {(item, group) for (_, item), (group, _) in active.items()}
        )
        result["batch"] += math.ceil(len(products) / 100)
        for key, (_, first) in list(active.items()):
            item = key[1]
            result["watches"] += 1
            result["missing"] += item not in catalog
            result["ambiguous"] += catalog.get(item) == 0
            result["singleton"] += products[item] == 1
            result["ten"] += products[item] >= 10
            result["hundred"] += products[item] >= 100
            if index == first:
                result["hit"] += 1
                del active[key]
    return result


class InterestReplay(unittest.TestCase):
    def test_report(self):
        report, follow = p.unpack()
        p.check(report, follow)
        peaks = json.loads(p.PEAK.read_bytes())
        p.check_peaks(report, peaks)
        self.assertEqual(
            hashlib.sha256(p.PEAK.read_bytes()).hexdigest(),
            "81a862b45641cb1ad6fa4a7984629b862979cc790fe265ad73c1d3b0d2a49572",
        )
        nov = peaks["cosmetics_november"]["2019-11-02"]
        self.assertEqual(
            [nov[name][6] for name in ("first", "items", "largest")], [1702, 1148, 42]
        )
        nov["first"][0] += 1
        with self.assertRaises(ValueError):
            p.check_peaks(report, peaks)
        self.assertEqual(
            hashlib.sha256(p.REPORT.read_bytes()).hexdigest(),
            "b83134f987bde022f76671da9ca1d80e204827ecc14d5a6a1c7fb6b3bf7b9a75",
        )
        self.assertEqual(
            hashlib.sha256(p.PAGES.read_bytes()).hexdigest(),
            "65e233cbe7c2243e14e3fd103ac000227b6ff30b12cc75fcacd7daa82ea80c8a",
        )
        self.assertEqual(report["electronics"]["rows"], 885129)
        self.assertEqual(report["cosmetics"]["rows"], 4102283)
        self.assertEqual(report["cosmetics"]["cases"]["return-10-14"]["hit"], 11)
        follow["electronics"]["split"] -= 1
        with self.assertRaises(ValueError):
            p.check(report, follow)

    def test_window_edges(self):
        self.assertEqual(p.data_windows("2019-10-01", "2019-10-29"), [])
        self.assertEqual(
            p.data_windows("2019-10-01", "2019-10-30"), [date(2019, 10, 2)]
        )
        self.assertEqual(
            p.data_windows("2020-02-01", "2020-03-29"),
            [date(2020, 2, 2), date(2020, 3, 1)],
        )

    def test_unique_observers_required_only_in_sensitivity(self):
        panel = p.new_panel()
        selected = next(i for i in range(1000) if p.assignment("demo", i)[0] < 10)
        for day in (0, 2):
            p.collect(panel, day, "view", 1, selected, "1.00")
        for day, people in [(14, [4, 4]), (15, [4, 7]), (16, [7, 7, 4])]:
            for who in people:
                p.collect(panel, day, "view", 1, who, "0.95")
        p.collect(panel, 15, "view", 1, 11, "0.94")
        detail = {}
        p.cohort("demo", panel, detail)
        self.assertEqual(detail["first"][:3], [1, 0, 0])
        self.assertEqual(detail["corroborated"][:3], [0, 0, 1])
        self.assertEqual(detail["later"], 1)

    def test_price_threshold(self):
        self.assertEqual(p.cents("1.90"), 190)
        self.assertEqual(p.cents("-2.50"), 0)
        self.assertEqual(p.cents("3.015"), 0)
        rows = [{}, {1: 0}, {1: 96}, {1: 95}, {1: 93}]
        self.assertEqual(p.observed(rows, 1, 100), 4)
        self.assertEqual(p.observed(rows, 1, 99), 5)
        self.assertEqual(p.observed(rows, 1, 97), 0)
        self.assertEqual(p.observed(rows, 2, 101), 0)

    def test_repeat_deduplicates_days_and_uses_only_last(self):
        panel = p.new_panel()
        for item in range(5):
            for _ in range(2):
                p.collect(panel, 0, "view", item, 8, "2.00")
        p.collect(panel, 1, "view", 1, 8, "1.00")
        p.collect(panel, 2, "cart", 1, 8, "")
        p.collect(panel, 4, "remove_from_cart", 1, 8, "")
        p.collect(panel, 1, "purchase", 2, 8, "")
        p.collect(panel, 0, "view", 3, 9, "0.90")
        p.collect(panel, 0, "view", 3, 8, "2.00")
        p.collect(panel, 14, "view", 1, 9, "1.90")
        p.collect(panel, 15, "view", 1, 9, "0.95")
        p.collect(panel, 14, "cart", 4, 8, "")
        users, counts = p.cohort("test", panel)
        self.assertEqual(counts, {"views": 6, "bought": 1, "unclear": 2, "usable": 3})
        self.assertEqual(len(users), 1)
        self.assertEqual(
            users[0][2],
            [(0, 0, False, False), (1, 2, True, True), (4, 0, False, False)],
        )
        self.assertEqual(panel[2][1], 3)

    def test_reference_ledger(self):
        rng = random.Random(31)
        products = range(155)
        prices = [
            {k: rng.choice([0, 105, 95]) for k in products if rng.randrange(4)}
            for _ in range(14)
        ]
        users = []
        for n in range(120):
            selected = list(products) if n == 0 else rng.sample(range(1, 100), 8) + [0]
            items = [
                (k, p.observed(prices, k, 100), bool(k % 2), bool(k % 3))
                for k in selected
            ]
            users.append((n % 100, n % 8, items))
        for signal, rate, _ in p.cases():
            costs = p.ledger(users, prices, signal, rate)
            for days in p.DURATIONS:
                self.assertEqual(
                    Counter(costs[str(days)]),
                    forward(users, prices, signal, rate, days),
                )

    def test_page_order_and_expiry(self):
        selected = [
            (0, 0, [(0, 1, True, False), (100, 0, True, False)]),
            (2, 1, [(0, 1, True, False), (101, 0, False, True)]),
            (10, 2, [(3, 0, True, False)]),
        ]
        interest = {k: 1 for k in range(102)}
        interest[100] = 6
        counts = p.pages(selected, interest)
        self.assertEqual(counts["direct_id"], 15)
        self.assertEqual(counts["direct_id_rows"], 100 + 2 * 14)
        self.assertEqual(counts["split_id_rows"], 200 + 2 * 14)
        self.assertEqual(counts["split_batch"], 15)
        self.assertEqual(counts["direct_popular"], 14)
        self.assertEqual(counts["direct_popular_rows"], 1400)
