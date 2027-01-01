"""Validate work per watch and interval against explicit price paths."""

import unittest
from copy import deepcopy
from itertools import pairwise, product

from optional import catch_cart as cart


class Cart(unittest.TestCase):
    def test_every_interval_and_missing_value(self):
        # Independent interval scan includes gaps, ties and drops still above the limit.
        for p in product((0, 80, 100, 110, 120), repeat=4):
            values = [0, *p]
            _, table = cart.timeline([[(100, values)]], 5)
            for (u, t), (all_rows, _) in table.items():
                observed = dict(zip(cart.FIELDS, all_rows, strict=True))
                path = values[u : t + 1]
                prices = [(x, y) for x, y in pairwise(path) if x and y]
                both = bool(path[0] and path[-1])
                dropped = both and any(x > y for x, y in prices)
                affordable = dropped and path[-1] <= 100
                enter = any(
                    path[i - 1] > 100 and all(0 < v <= 100 for v in path[i:])
                    for i in range(1, len(path))
                )
                pending = both and enter
                html = both and path[0] > 100 >= path[-1]
                self.assertEqual(observed["every"], int(both))
                self.assertEqual(
                    observed["shop_change"],
                    int(both and any(x != y for x, y in prices)),
                )
                self.assertEqual(observed["sku_change"], observed["shop_change"])
                self.assertEqual(observed["shop_drop"], int(dropped))
                self.assertEqual(observed["sku_drop"], int(dropped))
                self.assertEqual(observed["affordable"], int(affordable))
                self.assertEqual(observed["pending"], int(pending))
                self.assertEqual(observed["html"], int(html))
                self.assertEqual(observed["unsupported"], int(html and not pending))
                self.assertEqual(observed["first"], int(pending and path[-2] > 100))
                self.assertEqual(observed["html_first"], int(html and path[-2] > 100))

    def test_other_watch_in_same_shop(self):
        # Two shops with an unchanged watch each. Only one shop has a drop.
        stable = (100, [0, 90, 90, 90])
        hidden = (100, [0, 90, 120, 90])
        still_low = (100, [0, 90, 80, 70])
        above = (100, [0, 160, 150, 125])
        meta, costs = cart.timeline([[stable, hidden, still_low, above], [stable]], 4)
        self.assertEqual(meta, {"active": 1, "watches": 5, "target": 1})
        counts = cart.score(costs, {3})
        self.assertEqual(
            [counts["all"][k] for k in cart.METHODS], [5, 4, 4, 3, 3, 2, 1]
        )
        self.assertEqual([counts["active"][k] for k in cart.METHODS], [1] * 7)
        self.assertEqual(counts["all"]["html"], 0)
        self.assertEqual(counts["all"]["first"], 1)

    def test_empty_denominator(self):
        panel = cart.aggregate([[(100, [0, 90, 90, 90, 90, 90])]], 6)
        r = cart.summary(panel, 2, "ab", "all")
        self.assertEqual(r["passed"]["every"], [0, 0])
        self.assertGreater(r["totals"]["every"], 0)

    def test_pinned_same_evidence_and_tamper(self):
        doc = cart.read()
        for key in (
            "first",
            "html_first",
            "unsupported",
            "pending",
            "html",
            "shop_drop",
        ):
            damaged = deepcopy(doc)
            damaged["panels"]["2014"]["pairs"]["2_0_0"]["a"]["all"][key] = 0
            with self.assertRaises(ValueError):
                cart.check(damaged)

    def test_tenfold_claims_depend_on_cohort_and_comparator(self):
        # Count every paired schedule, including duplicated primary-only routes.
        panels = cart.read()["panels"].values()
        for scope, expected in (
            ("all", [320, 320, 320, 320, 160, 0]),
            ("active", [320, 160, 160, 0, 0, 0]),
        ):
            results = [
                cart.summary(panel, width, route, scope)
                for panel in panels
                for width in (1, 2)
                for route in ("a", "ab")
            ]
            self.assertEqual(sum(r["n"] for r in results), 320)
            self.assertEqual(
                [sum(r["passed"][m][0] for r in results) for m in cart.METHODS[:-1]],
                expected,
            )
            self.assertEqual(
                sum(r["passed"]["every"][1] for r in results),
                320 if scope == "all" else 0,
            )
            for r in results:
                self.assertEqual(
                    r["html_missed"] - r["missed"],
                    r["totals"]["pending"]
                    - r["totals"]["html"]
                    + r["totals"]["unsupported"],
                )
