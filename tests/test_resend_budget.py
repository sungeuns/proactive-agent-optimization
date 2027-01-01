"""Closed-form and exhaustive controls for the stale coupon budget replay."""

import json
import math
import unittest

from optional import resend_budget as replay


class ResendBudgetTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = replay.build()
        cls.panels = cls.data["panels"]

    def test_recreate(self):
        self.assertEqual(json.loads(replay.OUT.read_bytes()), self.data)
        self.assertEqual(
            self.data["discount_order"], [1, 8, 6, 11, 9, 12, 2, 10, 7, 5, 4, 3]
        )
        self.assertEqual(self.panels["pooled"]["n"], 79)
        self.assertEqual(len(set(replay.groups()["pooled"])), 79)

    def test_every_cap_matches_closed_form(self):
        # All k-subsets are equally represented. Expected queries are the sum
        # of tail counts before each permitted lookup, including a failed one.
        for k, key in enumerate(("none", "single", "pair")):
            cases = replay.groups()[key]
            self.assertEqual(len(cases), math.comb(12, k))
            for cap in range(1, 13):
                expected = sum(math.comb(12 - i, k) for i in range(cap))
                for goal in replay.GOALS:
                    stats = replay.summarize(cases, "discount", goal, cap)
                    self.assertEqual(stats["checks"], expected)
                    self.assertEqual(stats["worst"], min(cap, 13 - k))
                    for metric in ("missed_any", "missed_cheapest"):
                        self.assertEqual(
                            stats[metric], math.comb(12 - cap, k) if k else 0
                        )

    def test_order_is_not_an_oracle(self):
        # Both possible free codes are outside the observed discount prefix.
        for hidden in ((1,), (6,), (1, 6), ()):
            self.assertEqual(replay.search((), hidden, "discount", "any", 2), (2, None))
        self.assertEqual(replay.search((), (1,), "order", "any", 2), (2, 95000))
        self.assertEqual(replay.search((), (1,), "discount", "any", 12), (7, 95000))

    def test_upper_bounds_and_cheapest(self):
        for cases in replay.groups().values():
            for old, current in cases:
                truth = min((110000 - replay.AMOUNTS[i] for i in current), default=None)
                for mode in ("latest", "all", "discount", "order", "previous_first"):
                    count, chosen = replay.search(old, current, mode, "cheapest", 12)
                    self.assertEqual(chosen, truth)
                    self.assertLessEqual(count, 12)
                    if mode == "latest":
                        self.assertEqual(count, int(bool(current)))
                    elif mode == "all":
                        self.assertEqual(count, 12)

    def test_primary_and_rolled_positions(self):
        main = self.panels["primary_forced_stale"]["methods"]
        self.assertEqual(main["order_any_2"]["missed_cheapest"], 0)
        self.assertEqual(main["discount_any_2"]["missed_cheapest"], 5)
        self.assertEqual(main["discount_any_12"]["checks"], 105)
        self.assertEqual(main["all"]["checks"], 240)
        rolled = self.panels["pooled"]["methods"]
        self.assertEqual(rolled["order_any_2"]["missed_cheapest"], 60)
        self.assertEqual(rolled["discount_any_2"]["missed_cheapest"], 55)
        self.assertEqual(rolled["discount_any_12"]["checks"], 376)
        self.assertEqual(rolled["order_any_12"]["missed_cheapest"], 38)
        better = self.panels["better"]["methods"]["previous_first_any_12"]
        self.assertEqual(
            (better["checks"], better["missed_any"], better["missed_cheapest"]),
            (66, 0, 66),
        )

    def test_fallback_only_if_newest_revision_unseen(self):
        cases = self.panels["primary_scheduled"]["methods"]
        for policy, cost, missing, best in [
            ("initial_1", 15, 2, 3),
            ("discount_2", 18, 1, 1),
            ("order_2", 18, 0, 0),
            ("discount_12", 33, 0, 0),
        ]:
            stats = cases["v2_else_" + policy]
            self.assertEqual(
                (stats["checks"], stats["missed_any"], stats["missed_cheapest"]),
                (cost, missing, best),
            )
