"""Check one-shot quote scheduling directly from the two retained shop traces."""

import json
import unittest

from optional import gauge_limits as g


class BudgetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = json.loads(g.OUT.read_text())

    def test_upper_and_lower_intervals_including_exact_boundaries(self):
        for n in g.STEPS:
            for unit in (9700, 9747):
                for total in range(9941, 10050):
                    for kind in ("total", "fees"):
                        signal, lo, hi = g.band(unit, total, kind, n)
                        self.assertLessEqual(lo, total)
                        self.assertLessEqual(total, hi)
                        self.assertEqual(signal % n, 0)
                        self.assertEqual(hi, signal + (unit if kind == "fees" else 0))
        self.assertEqual(g.band(9700, 10000, "total", 500), (10000, 9700, 10000))
        self.assertEqual(g.band(9700, 10000, "fees", 500), (500, 9701, 10200))
        self.assertEqual(g.band(9700, 10001, "bit", 1), (0, 10001, None))

    def test_ambiguity_revoke_and_no_second_check(self):
        totals = [10002, 9999, 9990]
        labels = [g.band(9700, t, "total", 10) for t in totals]
        self.assertEqual(g.choose(labels, 9999, True), 3)
        self.assertEqual(g.choose(labels, 9999, False), 2)
        self.assertEqual(g.outcome(totals, 9999, 3, 3, 2), (0, 0, 0, 0))
        self.assertEqual(g.outcome(totals, 9999, 4, 3, 2), (1, 0, 1, 0))
        self.assertEqual(g.outcome(totals, 9999, 4, 1, 2), (1, 0, 0, 1))
        self.assertEqual(
            g.choose([g.band(9700, 10001, "bit", 1)], 10010, True), g.NEVER
        )

    def test_first_hit_by_direct_threshold_floor(self):
        # ceil(price / n) * n <= b iff price <= floor(b / n) * n.
        recorded = g.source.load()["shops"]
        expected = self.report["cohorts"]["grid"]
        for n in g.STEPS:
            first = any_count = 0
            for shop in recorded:
                for i, sku in enumerate(g.source.lab.SKUS):
                    prices = [case["truth"][sku][2] for case in shop["cases"]]
                    for b in g.GRID:
                        if b >= 10001 + i:
                            continue
                        candidates = [p for p in prices if p <= b]
                        if candidates:
                            first += candidates[0] <= b - b % n
                            any_count += min(candidates) <= b - b % n
            row = expected["methods"][f"total_{n}"]
            self.assertEqual((row["first"], row["any"]), (first, any_count))

    def test_transfer_and_revocation_denominators(self):
        groups = self.report["cohorts"]
        reference = groups["10000"]["methods"]
        self.assertEqual(reference["rotation"]["first"], 8)
        self.assertEqual(reference["oracle_first"]["first"], 50)
        self.assertEqual(reference["transfer_first"]["first"], 1)
        self.assertEqual(reference["oracle_any"]["any"], 96)
        self.assertEqual(reference["total_500"]["first"], 96)
        self.assertEqual(groups["9999"]["methods"]["total_500"]["checks"], 0)
        revoked = groups["withdraw"]["population"]
        self.assertEqual(
            revoked["eligible"] + revoked["cancelled_before_first"],
            groups["grid"]["population"]["eligible"] * 4,
        )
        self.assertEqual(revoked["registered"], revoked["revoked"] * 4)

    def test_replay_with_independent_store_api_observations(self):
        self.assertEqual(g.replay(), self.report)
