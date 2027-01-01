"""Exercise registration dates, incomplete panels and the decision table."""

import json
import unittest
from copy import deepcopy
from itertools import product

from optional import markup_market as lab


def page(day, amount="10", fee="2", seller="a", prime="no", tick=0):
    return f"1 item {day} {day * 86400 + tick} {seller} {amount} {fee} yes {prime}".encode().split()


class MarketTest(unittest.TestCase):
    def test_no_backfill_or_reassignment_of_first_registration(self):
        days = lab.source.parse(
            [
                page(0, tick=10),
                page(0, "11"),
                page(2, seller="b"),
                page(3),
                page(4, "9"),
                page(4, "8"),
                page(5, prime="yes"),
                page(6),
                page(7, fee="?"),
                page(8),
            ]
        )
        a = [
            (first, initial, pair)
            for s, first, initial, pair in lab.enroll(days, 8)
            if s == b"a"
        ]
        self.assertEqual(
            a,
            [
                (True, (1100, 200), ["no_page", "absent"]),
                (False, (1000, 200), ["conflict", "flags"]),
                (False, (1000, 200), ["noFee", (1000, 200)]),
            ],
        )
        self.assertEqual(len(list(lab.enroll(days, 7))), 3)

    def test_exclusion_and_counting_changes(self):
        counts = lab.Replay()
        counts.add("one", "seller", True, (100, 20), ["no_page", "absent"])
        counts.add("one", "seller", False, (100, 20), [(100, 20), (100, 10)])
        r = counts.finish()
        self.assertEqual(r["enrollment"]["planned"], 2)
        self.assertEqual(r["complete"]["first_only"]["watches"], 0)
        self.assertEqual(r["complete"]["5"]["watches"], 1)
        self.assertEqual(r["complete"]["5"]["paired"][lab.BOUNDS[0]]["gained"], 1)
        self.assertEqual(r["changes_5pct"]["rescued_with_same_unit"], 1)
        self.assertEqual(r["unobserved"], {"no_page": 1, "absent": 1})

    def test_every_decision_pattern_preserves_scores(self):
        examples = {}
        prices = list(product(range(1, 5), range(3)))
        for cap, gap, a, b in product(range(4), range(3), prices, prices):
            rows = ((5, gap), a, b)
            key = lab.pattern(rows, cap)
            scores = lab.evaluate(rows, cap)
            self.assertEqual(examples.setdefault(key, scores), scores)

    def test_bounds_against_every_assignment_of_small_missing_values(self):
        for cap, gap in product(range(4), range(5)):
            initial = (6, gap)
            points = list(product(range(1, cap + 2), range(cap + 2)))
            deltas = {}
            for x, y in product(points, repeat=2):
                scores = lab.evaluate((initial, x, y), cap)
                deltas[x, y] = tuple(
                    scores[m]["hits"] - scores[n]["hits"]
                    for m, n in lab.COMPARISONS[:2]
                )
            for x, y in product([*points, "absent"], repeat=2):
                actual = lab.partial(initial, [x, y], cap)
                completions = product(
                    points if isinstance(x, str) else [x],
                    points if isinstance(y, str) else [y],
                )
                possible = zip(*(deltas[p] for p in completions), strict=True)
                self.assertEqual(actual, tuple((min(v), max(v)) for v in possible))

    def test_guard_against_dropped_observations_and_overclaimed_hits(self):
        raw = lab.validate(json.loads(lab.OUT.read_bytes()))
        self.assertEqual(lab.source.digest(lab.OUT), lab.PIN)
        for name, totals in [
            ("1", (906395, 757584, 13113, 1193)),
            ("2", (158681, 119341, 1817, 82)),
        ]:
            panel = raw["panels"][name]
            self.assertEqual(
                (
                    panel["enrollment"]["planned"],
                    panel["enrollment"]["complete"],
                    panel["complete"]["5"]["policies"]["retry"]["hits"],
                    panel["all_bounds"][lab.BOUNDS[0]][0],
                ),
                totals,
            )
        for mutate in (
            lambda p: p["all_bounds"].clear(),
            lambda p: p["current_only_vs_registered_5pct"].pop("products"),
            lambda p: p["enrollment"].update(one_missing=0),
            lambda p: p["complete"]["5"]["policies"]["retry"].update(first_hit=0),
            lambda p: p["complete"]["5"]["paired"][lab.BOUNDS[1]].update(gained=0),
            lambda p: p["changes_5pct"].update(rescued_with_same_unit=999999),
        ):
            broken = deepcopy(raw)
            mutate(broken["panels"]["1"])
            with self.assertRaises(ValueError):
                lab.validate(broken)
