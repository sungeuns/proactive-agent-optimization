"""Cart control replay, including conditions where the apparent advantage vanishes."""

import json
import unittest
from fractions import Fraction

from optional.promo_budget import OUTPUT, SOURCE, N, attempt, compute, scenario


class PromoBudgetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.results = json.loads(OUTPUT.read_bytes())
        cls.curve = cls.results["caps"]["100000"]["face_curve"]

    def test_public_controls(self):
        self.assertEqual(compute(SOURCE), self.results)
        self.assertEqual(len(self.results["scenarios"]), 48)
        self.assertEqual(self.curve[12], [12, 78, 12])
        for b, (found, calls, absent) in enumerate(self.curve):
            self.assertEqual((found, calls, absent), (b, b * N - b * (b - 1) // 2, b))

    def test_equal_budgets_include_zero_and_stop_on_equality(self):
        self.assertEqual(attempt([1, 0], [3, 5], 5, 0), (0, 0))
        self.assertEqual(attempt([1, 0], [3, 5], 5, 2), (1, 1))
        self.assertEqual(attempt([1, 0], [3, 5], 4, 1), (0, 1))

    def test_caps_with_no_benefit(self):
        caps = self.results["caps"]
        self.assertEqual(caps["89999"]["eligible_changes"], 0)
        self.assertEqual(caps["90000"]["min_budget_for_all"], 1)
        self.assertEqual(caps["95000"]["min_budget_for_all"], 7)
        self.assertEqual(caps["104999"]["min_budget_for_all"], 12)
        self.assertEqual(caps["105000"]["min_budget_for_all"], 1)
        self.assertEqual(caps["105000"]["face_curve"][-1], [12, 12, 1])

    def test_all_nonempty_subsets(self):
        matrix = self.results["subsets"]
        self.assertEqual(sum(row[1] for row in matrix), 2**N - 1)
        self.assertEqual(sum(row[2] for row in matrix), N * 2 ** (N - 1))
        for n, sets, hits, calls in matrix:
            self.assertEqual(sets * n, hits)
            self.assertEqual(calls / hits, (n + 1) / 2)

    def test_incomplete_notice(self):
        d = scenario(self.curve, 6, Fraction(1, 10), Fraction(1, 2), Fraction(1, N))
        self.assertEqual(d["blind_hit"], d["signal_hit"])
        self.assertEqual(d["fallback_hit"], 0.075)
        self.assertEqual(d["fallback_break_even"], 0.1875)
        for m in self.results["scenarios"]:
            self.assertGreaterEqual(m["fallback_hit"], m["blind_hit"])
            self.assertAlmostEqual(
                m["fallback_break_even"], m["blind_calls"] - m["fallback_calls"]
            )

    def test_cost_saturation(self):
        u = Fraction(1, N)
        for p, r, h in [(1, 1, 1), (0, 1, u), (1, 0, u)]:
            self.assertEqual(scenario(self.curve, N, p, r, h)["fallback_break_even"], 0)
        self.assertEqual(
            scenario(self.curve, N, 1, 1, Fraction(9, 10))["blind_calls"], 1.6
        )
        self.assertEqual(scenario(self.curve, N, 1, 1, u)["blind_calls"], 6.5)
