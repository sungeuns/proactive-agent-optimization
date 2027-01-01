"""Invented freight observations and aggregate invariants. No archive required."""

import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from fractions import Fraction
from itertools import permutations
from random import Random
from unittest.mock import patch

from optional import catch_renew_charge_data as c


def item(day, delivered, price=10000, cost=2000, product="P", seller="A"):
    return c.olist.Order(
        seller, product, price, "AZ", "00000", "anon", day, delivered, cost
    )


class Watches(unittest.TestCase):
    def test_strictly_after_last_delivery_of_anchor_day(self):
        orders = [
            item(1, 2),
            item(1, 4),
            item(4, 6, 7500),
            item(5, 9),
            item(6, 7, 6500),
        ]
        for sample in permutations(orders):
            counts, watches = c.pairs(sample, "state", 95)
            self.assertEqual(counts["possible"], 1)
            self.assertEqual(watches[0].current.day, 5)
            self.assertEqual(watches[0].limit, 11400)

    def test_no_cherry_picking_after_conflicts_or_ineligible_unit(self):
        series = [item(1, 3), item(4, 5), item(8, 9, 5000)]
        for extra, reason in [
            (item(1, 2, cost=0), "anchorConflict"),
            (item(4, 7, 9000), "nextConflict"),
        ]:
            counts, watches = c.pairs([extra, *series], "state", 95)
            self.assertEqual(counts[reason], 1)
            self.assertFalse(watches)
        counts, watches = c.pairs(
            [item(1, 3, cost=2001), item(4, 6, price=11401), series[-1]], "state", 95
        )
        self.assertEqual(counts["over"], 1)
        self.assertFalse(watches)

    def test_scopes(self):
        first = item(1, 3)
        later = item(5, 7)
        for change, levels in [
            ({"buyer": "B"}, 2),
            ({"prefix": "11111"}, 1),
            ({"state": "XY"}, 0),
            ({"product": "X"}, 0),
            ({"seller": "C"}, 0),
        ]:
            for i, key in enumerate(("state", "prefix", "buyer")):
                _, watches = c.pairs([first, later._replace(**change)], key, 95)
                self.assertEqual(len(watches), int(i < levels))

    def test_cdf_and_median_require_completed_sales(self):
        first = item(1, 2)
        later = item(6, 8, 10400)
        orders = [first, later, item(2, 4, cost=1000), item(1, 3, seller="B", cost=500)]
        _, watches = c.pairs([first, later], "state", 95)
        extra = [
            item(2, 6, cost=0),
            item(5, 7, cost=0),
            item(10, 12, cost=0),
            item(1, 2, cost=0)._replace(state="XY"),
        ]
        for seq in (orders, orders + extra):
            (x,) = c.rankable(seq, watches)
            self.assertEqual(x.median, 1000)
            self.assertEqual(x.cdf, (1 + 5 * Fraction(2, 3)) / 7)


class Ranking(unittest.TestCase):
    def test_drop_in_freight_only(self):
        orders = [item(1, 3), item(5, 8, cost=1400)]
        _, watches = c.pairs(orders, "state", 95)
        row = c.sheet([list(c.rankable(orders, watches))])
        c.audit_sheet(row)
        self.assertEqual(row["noUnitDrop"], 1)
        checks = row["byBudget"]["1"]["arms"]
        self.assertEqual(checks["strict"]["checks"], 0)
        self.assertEqual(checks["remember"]["hits"], 1)
        self.assertEqual(checks["current"]["hits"], 1)

    def test_rounded_down_payment_is_only_a_filter(self):
        for method, step in c.FREIGHT_STEPS.items():
            for delta in (-1, 0, 1):
                orders = [item(1, 3), item(5, 8, 10400, cost=1000 + delta)]
                _, watches = c.pairs(orders, "state", 95)
                row = c.sheet([list(c.rankable(orders, watches))])
                decision = row["byBudget"]["1"]["arms"][method]
                self.assertEqual(decision["checks"], int(delta < step))
                self.assertEqual(decision["hits"], int(delta <= 0))

    def test_competition_against_naive_selection(self):
        rng = Random(109)
        for _ in range(30):
            pairs = []
            for product in range(25):
                initial = item(
                    1, 3, rng.randrange(7000, 12000), rng.randrange(5000), str(product)
                )
                current = item(
                    7, 9, rng.randrange(4000, 12000), rng.randrange(5000), str(product)
                )
                pairs.extend([initial, current])
            _, watches = c.pairs(pairs, "state", 95)
            ranked = list(c.rankable(pairs, watches))
            row = c.sheet([ranked])
            c.audit_sheet(row)
            for method, step in c.FREIGHT_STEPS.items():
                ordered = []
                for w in watches:
                    room = w.limit - w.current.price
                    charge = w.current.cost - w.current.cost % step
                    if room >= charge:
                        ordered.append(
                            (
                                Fraction(charge - room, w.limit),
                                w.current.product,
                                w.current.cost <= room,
                            )
                        )
                for n in c.BUDGETS:
                    answers = sorted(ordered)[:n]
                    arm = row["byBudget"][str(n)]["arms"][method]
                    self.assertEqual(
                        (arm["checks"], arm["hits"]),
                        (len(answers), sum(q[-1] for q in answers)),
                    )

    def test_calendar_and_threshold_boundaries(self):
        initial = item(1, 3)
        group = [
            c.Ranked(
                c.Watch(("AZ",), initial, item(i, i + 1), 11400),
                1000,
                Fraction(i - 5, 4),
            )
            for i in (6, 7, 8)
        ]
        self.assertEqual(sorted(map(len, c.queues(group, 7).values())), [1, 2])
        self.assertEqual(len(c.order(group, "cdf25")), 3)
        self.assertEqual(len(c.order(group, "cdf50")), 2)
        self.assertEqual(c.order(group, "cdf50"), c.order(group, "cdf")[:2])


class Aggregate(unittest.TestCase):
    def test_fast_path(self):
        with (
            patch.object(sys, "argv", ["tool"]),
            patch.object(c, "ZipFile", side_effect=AssertionError),
            redirect_stdout(io.StringIO()),
        ):
            c.main()

    def test_integrity(self):
        with (
            patch.object(sys, "argv", ["tool"]),
            patch.object(c, "PIN", "bad"),
            self.assertRaises(ValueError),
        ):
            c.main()
        with self.assertRaises(ValueError):
            c.replay(c.OUT)
        d = json.loads(c.OUT.read_bytes())
        c.audit(d)
        d["panels"]["state95"]["tables"]["day"]["byBudget"]["1"]["arms"]["current"][
            "hits"
        ] -= 1
        with self.assertRaises(ValueError):
            c.audit(d)
