"""Synthetic independent comparisons and tamper tests. No raw order data."""

import unittest
from copy import deepcopy
from itertools import product
from random import Random

from optional import catch_renew_outbid_orders as o


def sale(seller, day, unit=900, cost=100, prefix="10000", delivery=None):
    return o.source.Order(
        seller, "ITEM", unit, "RJ", prefix, "test", day, delivery or day + 1, cost
    )


class History(unittest.TestCase):
    def test_strict_delivery_and_prior_day(self):
        rows = [
            sale("A", 1, cost=10),
            sale("A", 2, cost=30, delivery=8),
            sale("B", 2, cost=5),
        ]
        self.assertEqual(o.previous(rows, "A", 8), (900, 10))
        self.assertEqual(o.previous(rows, "A", 9), (900, 30))
        rows.append(sale("A", 2, cost=29, delivery=8))
        self.assertEqual(o.previous(rows, "A", 9), "conflict")
        rows.append(sale("A", 3, cost=0))
        self.assertEqual(o.previous(rows, "A", 9), (900, 0))

    def test_no_leak_from_between_orders(self):
        a = sale("A", 1)
        b = sale("B", 2, delivery=9)
        x = sale("A", 9)
        y = sale("B", 16)
        pairs = list(o.pairs([a, b, x, y], "state"))
        self.assertEqual(pairs[-1][-1], [(900, 100), None])

    def test_area_and_date(self):
        rows = [
            sale("A", 1, unit=890, cost=300),
            sale("B", 8, prefix="20000"),
            sale("C", 31),
        ]
        data = o.compare(rows)
        self.assertEqual(data, o.compare(rows[::-1]))
        c = data["coverage"]
        self.assertEqual(c["state"]["7"]["pairs"], 1)
        self.assertEqual(c["state"]["7"]["strictFlip"], 1)
        self.assertEqual(c["state"]["30"]["pairs"], 3)
        self.assertEqual(c["prefix"]["30"]["pairs"], 1)
        self.assertEqual(c["buyer"]["7"]["pairs"], 0)


class Choice(unittest.TestCase):
    def test_strict_and_tie(self):
        for prefer in range(2):
            stats = o.blank()
            o.score(
                stats,
                sale("A", 7, cost=100),
                sale("B", 8, cost=99),
                [(900, 100), (900, 100)],
                prefer,
            )
            self.assertEqual(o.hits(stats["item"]), prefer)
            self.assertEqual(o.hits(stats["both"]), 1)
            self.assertEqual(stats["onlyFee"], 1)
            o.audit_row(stats)

    def test_unknown_may_hurt_publisher(self):
        stat = o.blank()
        o.score(
            stat,
            sale("B", 8, 930, 120),
            sale("A", 7, 900, 70),
            [(900, 150), (900, 100)],
        )
        self.assertEqual(stat["item"]["hitsA"], 1)
        self.assertEqual(stat["coldA"]["lost"], 1)
        self.assertEqual(stat["coldA"]["hitsB"], 0)
        o.audit_row(stat)

    def test_full_scan(self):
        rng = Random(93241)
        for _ in range(250):
            old = [(rng.randrange(5, 10), rng.randrange(6)) for _ in range(2)]
            now = [sale(s, 10, rng.randrange(5, 10), rng.randrange(6)) for s in "AB"]
            for prefer in range(2):
                stats = o.blank()
                o.score(stats, *now, old, prefer)
                o.audit_row(stats)
                ordered = sorted(range(2), key=lambda i: sum(old[i]))
                for arm, fa, fb in [
                    ("item", 0, 0),
                    ("coldA", 2, 0),
                    ("coldB", 0, 2),
                    ("last", 1, 1),
                    ("warmA", 2, 1),
                    ("warmB", 1, 2),
                    ("both", 2, 2),
                ]:
                    estimates = []
                    for j, k in enumerate(ordered):
                        extra = (0, old[k][1], now[k].cost)[(fa, fb)[j]]
                        estimates.append(now[k].price + extra)
                    first = min(range(2), key=lambda j: (estimates[j], j != prefer))
                    actual = now[ordered[first]]
                    ok = actual.price + actual.cost < min(map(sum, old))
                    self.assertEqual(stats[arm]["checksA"], int(first == 0))
                    self.assertEqual(o.hits(stats[arm]), int(ok))

    def test_coverage_and_invariants(self):
        d = o.verified()
        c = d["comparisons"]
        self.assertEqual(c["week"]["trials"], 358)
        self.assertEqual(c["week"]["targets"], 271)
        self.assertEqual(c["week"]["warmB"]["swap"], 113)
        self.assertEqual(c["excludingLargest"]["warmB"]["swap"], 0)
        self.assertEqual(d["coverage"]["prefix"]["30"]["both"], 0)

    def test_mutation(self):
        source = o.verified()
        for key, delta in product(("new", "lost", "hitsA", "hitsB"), (-1, 1)):
            doc = deepcopy(source)
            doc["comparisons"]["week"]["warmB"][key] += delta
            with self.assertRaises(ValueError):
                o.audit(doc)
        doc = deepcopy(source)
        doc["coverage"]["state"]["7"]["both"] += 1
        with self.assertRaises(ValueError):
            o.audit(doc)
