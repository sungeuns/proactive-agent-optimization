"""Check the synthetic replay against exact counts and all small threshold rules."""

import json
import unittest
from itertools import permutations

from optional import zone_scale as z


class Scale(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = json.loads(z.OUT.read_bytes())
        assert z.digest(z.OUT) == z.PIN

    def test_public_plan_and_sizes(self):
        self.assertEqual(self.doc["plan"], z.digest(z.PLAN))
        self.assertEqual(list(self.doc["sizes"]), ["5", "10", "25", "50", "100"])
        for n in z.SIZES:
            orders = list(z.orders(n))
            self.assertEqual(len(set(orders)), 2 * n)
            for i in range(n):
                self.assertEqual(
                    sorted(o[i] for o in orders), sorted(list(range(n)) * 2)
                )

    def test_hidden_discount_has_the_uniform_search_cost(self):
        for n in z.SIZES:
            m = self.doc["sizes"][str(n)]["exception"]
            self.assertNotIn("knownFive", m)
            self.assertNotIn("boundary", m)
            total = 2 * n * n
            for method in ("all", "sequential", "current"):
                self.assertEqual(m[method]["best"], total)
            self.assertEqual(m["current"]["checks"], total)
            self.assertEqual(m["all"]["checks"], total * n)
            self.assertEqual(m["sequential"]["checks"], n * n * (n + 1))
            self.assertEqual(m["adaptive"]["checks"], 2 * total - 2 * n)
            self.assertEqual(m["adaptive"]["best"], 4 * n)
            self.assertEqual(m["stale"]["miss"], total)
            for k in ("first", "cheapest"):
                self.assertEqual(m[k]["best"], 2 * n)

    def test_no_rate_guessed_on_a_different_item_can_bypass_final_check(self):
        order = (4, 3, 2, 1, 0)
        prices = (301, 301, 301, 301, 301)
        self.assertEqual(z.trial(order, prices, "adaptive"), (None, 2))
        self.assertEqual(z.trial(order, prices, "stale", (0,) * 5), (None, 1))
        self.assertEqual(z.trial(order, prices, "current", prices), (None, 0))

    def test_unknown_threshold_bisection_including_all_interior_prices(self):
        for threshold in range(6):
            for fee in (0, 1, 296, 297, 298, 299, 300, 301):
                rates = (fee,) * threshold + (0,) * (5 - threshold)
                for order in permutations(range(5)):
                    expected = next((i for i in order if i + rates[i] <= 300), None)
                    result, n = z.trial(order, rates, "boundary")
                    self.assertEqual(result, expected)
                    self.assertTrue(1 <= n <= 5)

    def test_exact_selection_in_each_shared_scenario(self):
        for n in z.SIZES:
            for name in z.STALE:
                rows = self.doc["sizes"][str(n)][name]
                self.assertEqual(rows, z.panel(n, name))
                for k in ("boundary", "knownFive", "all", "sequential", "current"):
                    r = rows[k]
                    self.assertEqual(r["best"], 0 if name == "none" else 2 * n)
                    self.assertEqual(r["silent"], 2 * n if name == "none" else 0)
                self.assertLessEqual(rows["knownFive"]["checks"], 4 * n)
                self.assertEqual(
                    rows["current"]["checks"], 0 if name == "none" else 2 * n
                )

    def test_regional_terms_can_be_stale_in_both_directions(self):
        data = self.doc["sizes"]["100"]
        self.assertEqual(data["ends"]["stale"]["checks"], 0)
        self.assertEqual(data["ends"]["stale"]["miss"], 200)
        self.assertEqual(data["free"]["stale"]["lower"], 198)
        self.assertEqual(data["none"]["stale"]["silent"], 200)
        self.assertEqual(data["none"]["stale"]["checks"], 200)

    def test_outcomes_conserve_eligible_and_quiet_cases(self):
        for n, rows in self.doc["sizes"].items():
            for methods in rows.values():
                for r in methods.values():
                    self.assertEqual(r["requests"], r["eligible"] + r["silent"])
                    self.assertEqual(r["eligible"], r["best"] + r["lower"] + r["miss"])
                    self.assertLessEqual(r["checks"], int(n) * r["requests"])
                    self.assertGreaterEqual(r["checks"], r["best"] + r["lower"])
