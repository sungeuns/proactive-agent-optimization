"""Counterexamples for treating previous coupon evidence as present eligibility."""

import json
import unittest
from unittest.mock import patch

from optional import recheck_coupon as rc


class CouponChanges(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.object(rc, "agent", side_effect=AssertionError):
            cls.data = rc.load()
        cls.states = cls.data["states"]

    def test_public_equality_and_fixed_totals(self):
        self.assertEqual(len({s["public"] for s in self.states.values()}), 1)
        self.assertEqual(len(self.states), 9)
        for j, r in enumerate(self.data["rates"]):
            self.assertEqual(r["unit"], 100200 + 800 * j)
            self.assertEqual(r["through"], r["unit"] - 94200)
            self.assertEqual(self.data["plain"][j], [0, 0, r["unit"]])
            for state in self.states.values():
                c = state["carts"][j]
                if c is not None:
                    net = r["unit"] - 10000
                    fee = 0 if net >= 94200 else 15000
                    self.assertEqual(c, [10000, fee, net + fee])

    def test_coupon_rejection_does_not_identify_a_winner(self):
        outcomes = {s["winner"] for s in self.states.values() if s["carts"][5] is None}
        self.assertEqual(outcomes, {None, 7, 8, 12})
        self.assertEqual(
            self.states["expired"]["carts"], self.states["restricted"]["carts"]
        )
        self.assertEqual(self.states["restored"]["carts"], self.states["open"]["carts"])

    def test_recent_quotes_can_be_rejected(self):
        changes = [
            c for c in self.data["changes"] if c["accepted"] and c["after"] is None
        ]
        self.assertEqual([c["to"] for c in changes], ["block6", "expired"])
        for c in changes:
            self.assertEqual(c["before"], [10000, 0, 94200])
            self.assertGreater(c["writeMs"], 0)
            self.assertLessEqual(c["writeMs"], c["decisionMs"])
            self.assertLess(c["decisionMs"], 5000)

    def test_unchanged_selected_item_can_lose(self):
        before = self.states["last"]
        after = self.states["both"]
        self.assertEqual((before["winner"], after["winner"]), (12, 6))
        self.assertEqual(before["carts"][11], after["carts"][11])
        self.assertEqual(before["carts"][11][2] - after["carts"][5][2], 4800)
        c = next(c for c in self.data["changes"] if c["to"] == "both")
        self.assertEqual(c["before"], c["after"])
        self.assertFalse(c["accepted"])

    def test_static_fallback_vs_exhaustive(self):
        reads = 0
        for state in self.states.values():
            eligible = [
                (r[2], n)
                for n, r in enumerate(state["carts"], 1)
                if r and r[2] <= 99000
            ]
            r = rc.replay(self.data["rates"], state["carts"], 7)
            self.assertEqual(r["item"], min(eligible)[1] if eligible else None)
            self.assertEqual(r["state"], "quoted" if eligible else "exhausted")
            reads += r["reads"]
        self.assertEqual(reads, 30)
        self.assertEqual(self.data["summary"]["staticEligibleReads"], 63)
        self.assertEqual(self.data["summary"]["actualCarts"], 136)

    def test_fixed_policy_all_128_subsets(self):
        # Synthetic combinations of measured public amounts. Not extra store reads.
        for mask in range(128):
            carts = self.states["open"]["carts"].copy()
            qualifying = []
            for k in range(7):
                if mask & (1 << k):
                    qualifying.append(k + 6)
                else:
                    carts[k + 5] = None
            expected = min(qualifying, default=None)
            for limit in range(1, 8):
                result = rc.replay(self.data["rates"], carts, limit)
                if expected and expected - 5 <= limit:
                    self.assertEqual(
                        result,
                        {"state": "quoted", "item": expected, "reads": expected - 5},
                    )
                else:
                    state = "exhausted" if limit == 7 else "hold"
                    self.assertEqual(
                        result, {"state": state, "item": None, "reads": limit}
                    )

    def test_budget_and_ambiguous_results_hold(self):
        rates = self.data["rates"]
        carts = self.states["block6"]["carts"].copy()
        self.assertEqual(
            rc.replay(rates, carts, 1), {"state": "hold", "item": None, "reads": 1}
        )
        self.assertEqual(rc.replay(rates, carts, 2)["item"], 7)
        for error in ("timeout", "wrong_item", [10000, 0, 94201]):
            carts[5] = error
            self.assertEqual(rc.replay(rates, carts, 7)["state"], "hold")

    def test_integrity_and_no_personal_projection(self):
        data = json.loads(rc.OUT.read_bytes())
        self.assertEqual(data["orders"], 0)
        self.assertNotRegex(
            json.dumps(data).lower(),
            r"04524|cookie|nonce|@|postcode|customer|session|cart.token|save10",
        )
        data["changes"][0]["after"] = data["changes"][0]["before"]
        with self.assertRaises(ValueError):
            rc.check(data)

    def test_timing_variation_does_not_mask_changed_decisions(self):
        other = rc.facts(self.data)
        self.assertNotIn("decisionMs", other["changes"][0])
        other["changes"][0]["accepted"] = False
        self.assertNotEqual(other, rc.facts(self.data))


if __name__ == "__main__":
    unittest.main()
