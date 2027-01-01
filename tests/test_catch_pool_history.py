"""Independent cases for shared pages and private baskets. Only synthetic rows."""

import unittest
from datetime import UTC, datetime, timedelta

from optional import catch_pool_history as h


def calculate(orders, n=220):
    codes = list(range(n))
    layouts = {k: h.layout(codes, w) for k, w in h.PAGES.items()}
    result = h.cost(orders, layouts, frozenset(range(100)))
    h.check_cost(result)
    return result


def line(day, invoice, code, price, qty=1, country="United Kingdom"):
    return (
        invoice,
        code,
        qty,
        datetime(2011, 7, 4, tzinfo=UTC) + timedelta(days=day),
        price,
        country,
    )


class Cohorts(unittest.TestCase):
    def test_overlapping_baskets(self):
        table = calculate([{1: 4, 100: 0}, {2: 2, 100: 6}, {100: 1, 1: 7}])
        self.assertEqual(table["base"]["personal"], 3)
        self.assertEqual(table["base"]["identical"], 2)
        self.assertEqual(table["base"]["unique"], 3)
        self.assertEqual(table["base"]["union"], 1)
        self.assertEqual(table["popular"]["active"], 2)
        self.assertEqual(table["popular"]["local"], 6)
        self.assertEqual(table["popular"]["local_slots"], 600)
        self.assertEqual(table["popular"]["slots"], 200)
        self.assertEqual(table["popular"]["hits"], 13)
        self.assertEqual(table["base"]["signals"], 20)
        self.assertEqual(table["base"]["residual"], 3)
        self.assertEqual(table["base"]["plus_hits"], 20)

    def test_sparse_is_more_expensive(self):
        study = calculate([{0: 1, 100: 4, 219: 3}])
        self.assertEqual(study["base"]["personal"], 1)
        self.assertEqual(study["popular"]["active"], 3)
        self.assertEqual(study["popular"]["slots"], 220)
        self.assertEqual(study["popular"]["hits"], 1)

    def test_unused_pages_and_no_watch(self):
        empty = calculate([])
        self.assertEqual(empty["popular"]["groups"], 3)
        self.assertEqual(empty["popular"]["local"], 0)
        self.assertEqual(empty["popular"]["slots"], 0)

    def test_large_orders_are_not_truncated(self):
        stats = calculate([dict.fromkeys(range(205), 1)])
        self.assertEqual(stats["base"]["personal"], 3)
        self.assertEqual(stats["base"]["personal_hits"], 100)
        self.assertEqual(stats["base"]["residual"], 2)
        self.assertEqual(stats["base"]["plus_hits"], 200)
        self.assertEqual(stats["popular"]["chosen"], 100)
        self.assertEqual(stats["small"]["hits"], 20)

    def test_popular_broadcast(self):
        stats = calculate([{i: 1} for i in range(100)])
        self.assertEqual(stats["popular"]["active"], 1)
        self.assertEqual(stats["base"]["personal"], 100)
        self.assertEqual(stats["base"]["residual"], 0)
        self.assertEqual(stats["base"]["covered"], 100)
        self.assertEqual(stats["base"]["hot_hits"], 100)

    def test_values_day_conflict_and_week_boundary(self):
        records = [
            line(-8, "t", "20000", 15),
            line(-7, "a", "10000", 20),
            line(-7, "a", "10000", 20),
            line(-7, "a", "20000", 16),
            line(-7, "a", "20000", 15),
            line(0, "b", "10000", 18),
            line(0, "u", "10000", 19),
            line(0, "u", "20000", 10),
            line(1, "d", "10000", 18),
            line(1, "e", "10000", 18),
            line(2, "f", "10000", 20),
            line(6, "g", "10000", 16),
            line(7, "h", "10000", 14),
            line(-6, "Ccancel", "10000", 21),
            line(-5, "i", "10000", 22, country="France"),
            line(-4, "j", "OTHER", 22),
            line(-3, "k", "10000", 22, qty=0),
            line(-2, "l", "10000", 0),
        ]
        data = h.summarize(records)
        first = data["history"][0]
        self.assertEqual(first["all"]["base"]["agents"], 1)
        self.assertEqual(first["all"]["base"]["wanted"], 2)
        self.assertEqual(first["all"]["base"]["signals"], 2)
        self.assertEqual(first["head"]["base"]["signals"], 0)
        self.assertEqual(first["tail"]["base"]["signals"], 2)
        self.assertEqual(first["all"]["popular"]["catalog"], 2)
        self.assertEqual(data["counts"]["training_catalog"], 1)

    def test_duplicate_order_dates_are_rejected(self):
        with self.assertRaises(ValueError):
            h.summarize([line(-7, "a", "12000", 20), line(-6, "a", "12000", 20)])

    def test_stored_counts_and_split(self):
        data = h.json.loads(h.FILE.read_bytes())
        observed = h.verify(data)
        full = observed["all"]
        self.assertEqual(full["base"]["personal"], 8206)
        self.assertEqual(full["popular"]["active"], 781)
        self.assertEqual(full["base"]["residual"] + 21, 7924)
        self.assertEqual(full["base"]["plus_hits"], 57157)
        self.assertEqual(full["base"]["signals"], 92528)
        self.assertEqual(full["base"]["personal_hits"], 45482)
        self.assertEqual(full["popular"]["hits"], 17749)
        self.assertLess(
            observed["hundredth"]["base"]["personal"],
            observed["hundredth"]["popular"]["active"],
        )
        for week in data["history"]:
            a = week["all"]["base"]
            b = week["head"]["base"]
            c = week["tail"]["base"]
            self.assertEqual(a["residual"], c["personal"])
            self.assertEqual(a["covered"], a["agents"] - c["agents"])
            self.assertEqual(a["hot_hits"], b["signals"])
            self.assertEqual(a["plus_hits"], b["signals"] + c["personal_hits"])

    def test_changed_data_is_rejected(self):
        data = h.json.loads(h.FILE.read_bytes())
        data["history"][0]["all"]["popular"]["active"] += 1
        with self.assertRaises(ValueError):
            h.verify(data)

    def test_no_ids_saved(self):
        data = h.json.loads(h.FILE.read_bytes())
        for week in data["history"]:
            self.assertEqual(set(week), set(h.LABELS))
            for trial in week.values():
                self.assertTrue(
                    all(
                        type(i) is int
                        for stats in trial.values()
                        for i in stats.values()
                    )
                )
                self.assertEqual(set(trial["base"]), set(h.KEYS))
                for key in h.PAGES:
                    self.assertEqual(set(trial[key]), set(h.PUBLIC))
