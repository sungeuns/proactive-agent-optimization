"""Independent tiny cart populations and provenance checks, no source downloads."""

import json
import unittest
from collections import Counter
from copy import deepcopy
from itertools import product
from random import Random

from optional import catch_renew_reprice_history as r


def row(item="A", area="SP", day=95, fee=100, delivery=None, seller="s"):
    return r.source.Order(
        seller,
        item,
        5000,
        area,
        "12345",
        "buyer",
        day,
        day + 1 if delivery is None else delivery,
        fee,
    )


def population(*orders):
    return r.trial(orders, 100)["groups"]["all"]


class Replay(unittest.TestCase):
    def test_cuts(self):
        panel = population(
            row(day=9),
            row(day=10, fee=99),
            row(day=10),
            row(day=98, delivery=100),
            row(day=99, delivery=99),
            row(day=100),
            row(day=127),
            row(day=128),
        )
        self.assertEqual(panel["volume"]["watches"], 2)
        self.assertEqual(panel["volume"]["subsequent"], 2)
        self.assertEqual(panel["fees"]["pair"]["totals"]["events"], 1)
        self.assertEqual(panel["fees"]["pair"]["totals"]["affected"], 2)

    def test_no_scope_leak(self):
        x = [
            row(),
            row("B", "RJ"),
            row("A", "RJ", 100),
            row("A", day=101, seller="other"),
        ]
        plan = population(*x)
        self.assertEqual(plan["volume"]["bothSeenButSeparate"], 1)
        self.assertEqual(plan["volume"]["targets"], 0)
        for name in ["sku", "area"]:
            self.assertEqual(plan["fees"][name]["totals"]["events"], 1)
        self.assertEqual(r.trial(x, 100)["common"], 1)

    def test_views_keep_distinct_denominators(self):
        prior = [row(), row(fee=170), row(area="RJ"), row("B", "SP"), row("B", "SP")]
        current = [row(day=101), row(day=105), row("B", day=108)]
        d = population(*prior, *current)
        t = d["fees"]["pair"]["totals"]
        self.assertEqual(
            [t[k] for k in ("events", "shop", "sku", "area", "narrower", "affected")],
            [2, 10, 5, 8, 5, 4],
        )
        self.assertEqual(t["shopCells"], 6)
        self.assertEqual(d["volume"]["variedFees"], 1)
        self.assertEqual(d["fees"]["area"]["totals"]["affected"], 4)
        self.assertEqual(d["fees"]["sku"]["totals"]["affected"], 5)
        self.assertEqual(d["coalesced"]["7"]["shop"], 10)
        self.assertEqual(d["coalesced"]["28"]["shop"], 5)
        self.assertEqual(population(*current[::-1], *prior[::-1]), d)

    def test_pressure(self):
        for size in (1, 10, 11, 49, 50, 100):
            old = [row(str(i), day=58 + i % 40) for i in range(size)]
            future = [row(str(i), day=100 + i % 28) for i in range(size)]
            group = r.trial(old + future, 100)["groups"][r.bucket(size)]
            r.validate_group(group)
            pair = group["fees"]["pair"]
            for k in r.BUDGETS:
                for s in r.RANKS:
                    hit = pair["probes"][str(k)][s]
                    self.assertEqual(hit["events"], min(k, size))
                    self.assertEqual(hit["cartChecks"], min(k, size) * size)
            self.assertEqual(pair["totals"]["ten"], size if size >= 10 else 0)
            self.assertEqual(pair["totals"]["hundred"], size if size >= 100 else 0)

    def test_panel_not_trained_on_target(self):
        tests = [row()] * 4 + [row("B", day=97), row("C", day=96)]
        panel = population(*tests, row("B", day=100))["fees"]["pair"]["probes"]["1"]
        self.assertEqual(panel["popular"]["events"], 0)
        self.assertEqual(panel["recent"]["events"], 1)
        self.assertEqual(panel["popular"]["ceiling"], 1)

    def test_manual_spread(self):
        sample = [row()] * 3 + [row("B", "SP")] * 2 + [row("C", "RJ")] * 2
        choices = r.select(sample, 2)
        self.assertEqual(choices["popular"], [("A", "SP"), ("B", "SP")])
        self.assertEqual(choices["spread"], [("A", "SP"), ("C", "RJ")])
        self.assertEqual(r.select(sample[::-1], 2), choices)

    def test_coalescing(self):
        weights = Counter(
            {("A", "SP"): 1, ("A", "RJ"): 5, ("B", "SP"): 2, ("B", "RJ"): 3}
        )
        change = {("A", "SP"): 0, ("B", "SP"): 6, ("B", "RJ"): 7}
        for t, expected in (
            (1, (3, 33, 16, 14, 6)),
            (7, (2, 22, 16, 11, 6)),
            (28, (1, 11, 11, 11, 6)),
        ):
            result = r.campaigns(weights, change, t)
            self.assertEqual(tuple(result[k] for k in r.COHORT), expected)

    def test_independent_small_panels(self):
        rng = Random(291)
        keys = list(product("ABCD", ("SP", "RJ", "BA")))
        for _ in range(100):
            old = [rng.choice(keys) for _ in range(rng.randint(1, 45))]
            later = {rng.choice(keys) for _ in range(8)}
            d = population(
                *(row(a, b) for a, b in old), *(row(a, b, 100) for a, b in later)
            )
            r.validate_group(d)
            focus = {k for k in later if k in old}
            totals = d["fees"]["pair"]["totals"]
            self.assertEqual(totals["affected"], sum(k in focus for k in old))
            self.assertEqual(totals["shop"], len(focus) * len(old))
            self.assertEqual(
                totals["sku"], sum(a == b for (a, _), (b, _) in product(focus, old))
            )
            ranking = sorted(set(old), key=lambda c: (-old.count(c), c))
            for n in r.BUDGETS:
                h = d["fees"]["pair"]["probes"][str(n)]["popular"]
                self.assertEqual(h["events"], sum(k in focus for k in ranking[:n]))
                self.assertEqual(
                    h["affected"], sum(k in focus and k in ranking[:n] for k in old)
                )

    def test_pinned(self):
        self.assertEqual(r.source.digest(r.OUT), r.PIN)
        d = json.loads(r.OUT.read_bytes())
        r.validate(d)
        altered = deepcopy(d)
        altered["periods"][r.WINDOWS["heldOut"]]["groups"]["all"]["fees"]["pair"][
            "probes"
        ]["3"]["popular"]["events"] += 1
        with self.assertRaises(ValueError):
            r.validate(altered)
        group = d["periods"][r.WINDOWS["heldOut"]]["groups"]["all"]
        group["coalesced"]["28"]["area"] = -1
        with self.assertRaises(ValueError):
            r.validate_group(group)
