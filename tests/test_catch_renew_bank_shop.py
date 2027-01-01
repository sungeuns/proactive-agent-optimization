"""Independent assertions on cart budget allocation, real snapshots and queue order."""

import json
import unittest
from itertools import product

from optional import catch_renew_bank_shop as shop
from optional import catch_renew_bank_shop_pool as pool
from optional import catch_renew_bank_shop_queue as queue
from optional import catch_renew_bank_shop_rotation as rotation


class StoreBank(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = json.loads(shop.OUT.read_bytes())
        cls.report = shop.check(cls.raw)
        cls.shared = pool.check(cls.raw)

    def test_all_guests(self):
        self.assertEqual(shop.digest(shop.OUT), shop.PIN)
        self.assertEqual(
            sum(len(d["guests"]) for s in self.raw["stores"] for d in s["days"]), 464
        )
        for name in shop.STEPS:
            records = shop.csv(self.raw["stores"][0], name)
            self.assertEqual(records, (shop.EX / f"{name}.csv").read_bytes())
            self.assertEqual(len(records.splitlines()), 225)
            self.assertEqual(
                sum(line.endswith(b",0") for line in records.splitlines()), 2
            )

    def test_mutations(self):
        for issue in ("calendar", "amount", "fee", "hold", "time", "missing"):
            data = json.loads(shop.OUT.read_bytes())
            row = data["stores"][0]["days"][8]
            if issue == "calendar":
                row["day"] = 7
            if issue == "amount":
                row["guests"][1]["cart"][-1] += 1
            if issue == "fee":
                row["early"]["fee"] += 1000
            if issue == "hold":
                row["settled"]["items"][0][1] = 0
            if issue == "time":
                row["guests"][0]["finish"] = 0
            if issue == "missing":
                row["guests"].pop()
            with self.assertRaises(ValueError):
                shop.check(data)

    def test_shared_truth(self):
        for stage, expected in (
            ("early", [(10, 64), (36, 64), (36, 42), (46, 56), (36, 42), (46, 56)]),
            ("settled", [(10, 64), (37, 64), (37, 39), (51, 53), (39, 39), (53, 53)]),
        ):
            for arm, pair in zip(shop.ARMS, expected, strict=True):
                row = self.report[stage, "all", arm]
                self.assertEqual(row["episodes"], 78)
                self.assertEqual((row["hits"], row["paid"]), pair)
        self.assertEqual(self.report["early", "all", "bank"]["repeats"], 2)
        self.assertEqual(self.report["early", "all", "bank"]["mismatch"], 6)

    def test_no_borrowing(self):
        for arm in ("rigid", "bank"):
            events = [[(v, False)] * 8 for v in [102000, 100000] * 14]
            calls = [len(a) for a, _ in shop.schedule(events, arm)]
            self.assertEqual(sum(calls), 32)
            self.assertEqual(sum(calls[:7]), 8)
            self.assertEqual(calls[0:4], [0, 8, 0, 0])
            self.assertEqual(
                list(shop.schedule(events[:11], arm)),
                list(shop.schedule(events, arm))[:11],
            )

    def test_queue(self):
        for args, hits, upper in [
            ((8, False, False), 64, 64),
            ((2, False, False), 58, 58),
            ((2, True, False), 62, 62),
            ((2, True, True), 58, 62),
        ]:
            r = self.shared[("settled", "all8", True, *args)]
            self.assertEqual((r["hit"], r["upper"]), (hits, upper))
        self.assertEqual(
            self.shared["settled", "spill", True, 8, False, False]["hit"], 58
        )

    def test_maximum_by_small_assignments(self):
        # Enumerate assigning different episodes to day 0, day 7, day 8 or no day.
        choices = ([0], [7], [0, 7], [7, 8])
        for windows in product(choices, repeat=3):
            for carry, keep in product(range(2), repeat=2):
                best = 0
                for booked in product(
                    *([None] + (w if keep else w[:1]) for w in windows)
                ):
                    actual = [d for d in booked if d is not None]
                    if len(set(actual)) != len(actual):
                        continue
                    if sum(d >= 7 for d in actual) > 1 + min(carry, 1 - (0 in actual)):
                        continue
                    best = max(best, len(actual))
                self.assertEqual(pool.maximum(windows, 2, 1, carry, 1, keep), best)

    def test_order_sweep(self):
        stats = queue.build(self.raw)
        self.assertEqual(stats, json.loads(queue.OUT.read_bytes()))
        self.assertEqual(stats["hist"]["duration"], [[62, 14, 4, 5040]])

    def test_new_calendars(self):
        self.assertEqual(shop.digest(rotation.OUT), rotation.PIN)
        first, second = rotation.audit(json.loads(rotation.OUT.read_bytes()))
        self.assertEqual(first["upper"], second["upper"])
        self.assertEqual(first["duration"]["best"], 5040)
        self.assertEqual(second["duration"]["best"], 0)
        self.assertEqual(second["duration"]["hits"][:2], [29, 31])
        self.assertEqual(second["listed"]["best"], 3600)
