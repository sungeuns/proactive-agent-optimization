"""Check coupon-order replay without starting a store or a mailbox."""

import json
import unittest
from itertools import permutations
from math import comb, factorial

from optional import perk_replay as replay


class ReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.results = json.loads(replay.OUT.read_bytes())

    def test_rotations_and_panel_choice_agree(self):
        for n in replay.SIZES:
            rows = list(replay.shifts(n))
            self.assertEqual(len(rows), 4 * n)
            self.assertEqual(
                replay.evaluate(rows, n, False), self.results["shifts"][str(n)]
            )
            stats = self.results["shifts"][str(n)]["100000"]
            self.assertEqual(stats["single"], 4 * n)
            self.assertEqual(stats["by"]["first"]["found"], 4)
            self.assertEqual(stats["by"]["first_ok"]["quotes"], 2 * n * (n + 1))

    def test_expected_uniform_order_matches_enumeration(self):
        for amounts in (
            (10000, 25000),
            (10000, 25000, 25, 15000),
            (11500, 5000, 8000, 19),
        ):
            rows = [c for c in replay.unique_terms() if c["amount"] in amounts]
            n = len(rows)
            expected = replay.evaluate([rows], n, True)
            expanded = replay.evaluate(permutations(rows), n, False)
            for cap, stats in expected.items():
                for name, values in stats["by"].items():
                    for key, amount in values.items():
                        raw = expanded[cap]["by"][name][key] / factorial(n)
                        self.assertAlmostEqual(raw, amount, places=4)

    def test_population_by_number_of_matches(self):
        rows = replay.unique_terms()
        self.assertEqual(len(rows), 17)
        for n in replay.SIZES:
            for cap in replay.CAPS:
                eligible = sum((replay.oracle(c) or 1_000_000) <= cap for c in rows)
                stats = self.results["sets"][str(n)][str(cap)]
                self.assertEqual(stats["groups"], comb(17, n))
                self.assertEqual(stats["none"], comb(17 - eligible, n))
                self.assertEqual(stats["single"], eligible * comb(17 - eligible, n - 1))
                target = stats["groups"] - stats["none"]
                by = stats["by"]
                self.assertEqual(by["rank"]["quotes"], target)
                self.assertEqual(by["all"]["quotes"], comb(17, n) * n)
                self.assertEqual(by["first_ok"]["quotes_none"], stats["none"] * n)
                for key in ("all", "prove", "rank"):
                    self.assertEqual(by[key]["cheapest"], target)
                for key in ("first_ok", "face_ok", "floor_ok"):
                    self.assertEqual(by[key]["found"], target)
                self.assertLessEqual(by["floor_ok"]["quotes"], by["prove"]["quotes"])

    def test_reject_ambiguous_order_and_bad_group(self):
        row = replay.unique_terms()[0]
        with self.assertRaises(ValueError):
            replay.prepare([row, row | {"code": "another"}])
        with self.assertRaises(ValueError):
            replay.evaluate([[row]], 2, True)

    def test_strong_baseline_cost_and_quality(self):
        stats = self.results["sets"]["12"]["100000"]
        self.assertEqual(
            stats["by"]["floor_ok"],
            {
                "quotes": 8307,
                "quotes_none": 108,
                "found": 6175,
                "cheapest": 2171,
                "extra_krw": 12512500,
            },
        )
        self.assertEqual(stats["by"]["prove"]["quotes"], 38480)
        self.assertEqual(stats["by"]["rank"]["quotes"], 6175)

    def test_higher_ceiling_removes_most_of_the_first_hit_cost_gap(self):
        variants = self.results["sets"]["12"]
        self.assertEqual(variants["94999"]["by"]["rank"]["quotes"], 0)
        self.assertEqual(variants["95000"]["by"]["rank"]["quotes"], 4368)
        for ceiling, delta, optimal in (("105000", 2, 1731), ("109999", 0, 1730)):
            by = variants[ceiling]["by"]
            self.assertEqual(by["floor_ok"]["quotes"] - by["rank"]["quotes"], delta)
            self.assertEqual(by["floor_ok"]["cheapest"], optimal)
            self.assertEqual(by["rank"]["cheapest"], 6188)
