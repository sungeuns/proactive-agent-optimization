"""Tests use invented orders or published aggregate counts only."""

import unittest
from copy import deepcopy
from itertools import permutations
from random import Random

from optional import catch_renew_floor_history as f


def sale(day, delivered, price=10000, cost=2000, seller="A", product="P", state="RJ"):
    return f.source.Order(
        seller, product, price, state, "00000", "anonymous", day, delivered, cost
    )


def naive(orders):
    """Full scans test independence of calendar boundaries and history keys."""
    for r in sorted(orders, key=lambda order: order.day):
        completed = [o for o in orders if o.delivered < r.day and o.seller == r.seller]
        sku = [o for o in completed if o.product == r.product]
        area = [o for o in completed if o.state == r.state]
        zone = [o for o in sku if o.state == r.state]

        def last(group, field):
            if not group:
                return None
            day = max(o.day for o in group)
            values = {field(o) for o in group if o.day == day}
            return next(iter(values)) if len(values) == 1 else None

        def period(o):
            return f.date.fromordinal(o.day).isoformat()[:7]

        now = [o for o in orders if period(o) == period(r) and o.seller == r.seller]
        near = [o for o in now if o.state == r.state]
        price = last(sku, lambda o: o.price)
        total = last(zone, lambda o: o.price + o.cost)
        latest = last(zone, lambda o: o.cost)
        caps = [
            None if x is None else x * p // 100
            for x, p in ((price, 99), (price, 95), (price, 90), (total, 95))
        ] + [2500, 5000, 10000]
        costs = [
            0,
            min(o.cost for o in now),
            min(o.cost for o in near),
            r.cost,
            min((o.cost for o in area), default=None),
            latest,
            None if latest is None else max(0, latest - 200),
            None if latest is None else max(0, latest - 500),
        ]
        yield period(r), r.price, caps, costs, len(near) == 1


class Chronology(unittest.TestCase):
    def test_completed_strictly_before_purchase(self):
        early = sale(1, 8, price=20001, cost=300)
        later = sale(2, 10, price=5000, cost=0)
        obs = sale(10, 12)
        for sequence in permutations([early, later, obs]):
            _, _, caps, fees, _ = list(f.scenarios(sequence))[-1]
            self.assertEqual(caps[:4], [19800, 19000, 18000, 19285])
            self.assertEqual(fees[4:], [300, 300, 100, 0])

    def test_conflict_then_newer_consensus(self):
        orders = [
            sale(1, 3, cost=50),
            sale(1, 2, cost=100),
            sale(1, 4, cost=50),
            sale(5, 7, cost=600),
            sale(8, 9),
        ]
        rows = list(f.scenarios(orders))
        self.assertEqual(rows[-2][2][:4], [9900, 9500, 9000, None])
        self.assertEqual(rows[-2][3][4:], [50, None, None, None])
        self.assertEqual(rows[-1][2][3], 10070)
        self.assertEqual(rows[-1][3][4:], [50, 600, 400, 100])

    def test_future_order_affects_only_hindsight(self):
        rows = [sale(1, 3), sale(5, 8, cost=500)]
        before = list(f.scenarios(rows))[1]
        after = list(f.scenarios(rows + [sale(9, 11, cost=0)]))[1]
        self.assertEqual(before[2], after[2])
        self.assertEqual(before[3][3:], after[3][3:])
        self.assertEqual(before[3][1:3], [500, 500])
        self.assertEqual(after[3][1:3], [0, 0])

    def test_against_naive_scan(self):
        rng = Random(320)
        orders = []
        for i in range(150):
            day = rng.randint(1, 80)
            orders.append(
                sale(
                    day,
                    day + rng.randrange(11),
                    800 + rng.randrange(2500),
                    rng.randint(0, 90) * 5,
                    rng.choice("ABC"),
                    rng.choice("xy"),
                    rng.choice(("SP", "RJ")),
                )
            )
        self.assertEqual(list(f.scenarios(orders)), list(naive(orders)))

    def test_strict_floor_and_unknown(self):
        row = f.blank()
        f.record(row, 1000, 1100, [0, 99, 100, 100, 101, None, None, None], False)
        self.assertEqual(row["eligible"], 1)
        self.assertEqual(row["state"]["checks"], 1)
        self.assertEqual(row["past"]["missed"], 1)
        self.assertEqual(row["last"]["unknown"], 1)
        self.assertEqual(row["last"]["checks"], 1)
        f.audit_row(row)

    def test_band_endpoints(self):
        rows = [sale(1, 3)]
        rows += [
            sale(10, 11, 9500 - x) for x in (-1, 0, 500, 501, 1000, 1001, 2000, 2001)
        ]
        _, bands = f.compare(rows)
        n = [f.summarize(bands["item95"][k])["total"]["orders"] for k in f.BANDS]
        self.assertEqual(n, [2, 2, 2, 1])

    def test_months_without_opportunity_and_misses_are_not_wins(self):
        five = {}
        for i, (n, e) in enumerate([(99, 1), (100, 0), (100, 1), (100, 10), (100, 11)]):
            row = five[i] = f.blank()
            for j in range(n):
                cutoff = 1 if j < e else 2
                f.record(row, 100, 101, [0, 0, 0, cutoff, 2, 2, 0, 0], False)
            f.audit_row(row)
        stats = f.summarize(five)
        self.assertEqual([stats["large"], stats["tested"]], [4, 3])
        self.assertEqual(stats["hits"]["past"], [0, 0])
        self.assertEqual(stats["hits"]["exact"], [2, 1])


class Replay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = f.verified()

    def test_results(self):
        panel = self.doc["summary"]["item95"]
        self.assertEqual(panel["tested"], 15)
        self.assertEqual(panel["hits"]["exact"], [0, 0])
        self.assertEqual(panel["total"]["past"]["missed"], 66)
        self.assertEqual(panel["total"]["candidates"], 3987)
        self.assertEqual(panel["total"]["eligible"], 896)
        self.assertEqual(self.doc["summary"]["R100"]["total"]["eligible"], 44009)
        self.assertEqual(
            self.doc["segments"]["delivered95"]["to10"]["hits"]["state"], [9, 0]
        )

    def test_tamper_rejected(self):
        for edit in (
            lambda d: d["summary"]["item95"]["hits"].update(state=[1, 0]),
            lambda d: d["months"]["R100"]["2018-05"]["exact"].update(missed=1),
            lambda d: d["bands"]["delivered95"]["to5"].pop("2018-04"),
            lambda d: d["counts"].update(orders=3),
        ):
            modified = deepcopy(self.doc)
            edit(modified)
            with self.assertRaises(ValueError):
                f.audit(modified)
