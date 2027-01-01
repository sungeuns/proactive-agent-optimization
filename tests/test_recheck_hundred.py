"""Independent counts from the five frozen WooCommerce truth tables."""

import json
import unittest
from copy import deepcopy
from unittest.mock import patch

from optional import recheck_hundred as lab


class HundredProducts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.object(lab, "agent", side_effect=AssertionError):
            cls.data = lab.load()
        cls.rounds = cls.data["rounds"]

    def test_signal_matches_all_500_independent_carts(self):
        yes = no = 0
        for r in self.rounds.values():
            self.assertEqual(
                (r["items"], r["signals"], len(r["truth"])), (100, 100, 100)
            )
            for n, cart in enumerate(r["truth"], 1):
                self.assertEqual(n in r["eligible"], cart is not None)
                if cart is None:
                    no += 1
                else:
                    yes += 1
                    self.assertEqual(cart, [10000, 0, 90000 + 9000 * (n - 1) // 99])
        self.assertEqual((yes, no), (13, 487))

    def test_agent_and_same_information_baseline(self):
        for r in self.rounds.values():
            ranked = sorted(
                (c[2], n) for n, c in enumerate(r["truth"], 1) if c and c[2] <= 99000
            )
            expected = ranked[0][1] if ranked else None
            self.assertEqual((r["agent"], r["sameInfo"]), (expected, expected))
            if expected:
                self.assertEqual(r["quote"], r["truth"][expected - 1])
        self.assertEqual(self.rounds["cluster"]["agent"], 91)
        self.assertEqual(self.rounds["last"]["quote"], [10000, 0, 99000])
        self.assertEqual(self.rounds["first"]["quote"], [10000, 0, 90000])

    def test_frozen_sequential_counts(self):
        total_base = total_agent = 0
        for name, r in self.rounds.items():
            calls = 1
            for cart in r["truth"]:
                calls += 5
                if cart:
                    break
            counters = self.data["summary"]["perRound"][name]
            self.assertEqual(counters["sequentialCalls"], calls)
            self.assertEqual(counters["candidateCalls"], counters["sameInfoCalls"])
            if r["eligible"]:
                total_base += calls
                total_agent += counters["candidateCalls"]
        self.assertEqual((total_base, total_agent), (1064, 24))
        self.assertEqual(self.data["summary"]["actualAgentCarts"], 4)
        self.assertEqual(self.data["summary"]["actualVerificationCarts"], 500)
        self.assertEqual(self.data["summary"]["actualLists"], 11)

    def test_unknown_is_not_evidence_of_no_eligibility(self):
        self.assertEqual(self.data["missing"], {"state": "hold"})
        none = self.rounds["none"]
        self.assertEqual(none["eligible"], [])
        self.assertIsNone(none["quote"])
        self.assertEqual(none["truth"], [None] * 100)
        self.assertEqual(lab.compare(none)["candidateCalls"], 1)

    def test_extra_uncompressed_bytes(self):
        for r in self.rounds.values():
            self.assertEqual(r["baseBytes"], 91961)
            # JSON true is one byte shorter than false.
            self.assertEqual(r["coverageBytes"], 112981 - len(r["eligible"]))
            self.assertGreater(r["coverageBytes"] / r["baseBytes"], 1.22)

    def test_wrong_winner_or_missing_product_is_rejected(self):
        for field, value in [
            ("agent", 92),
            ("signals", 99),
            ("sameInfo", 100),
            ("quote", None),
        ]:
            data = deepcopy(self.data)
            data["rounds"]["cluster"][field] = value
            with self.assertRaises(ValueError):
                lab.check(data)

    def test_private_fields_not_persisted(self):
        self.assertEqual(self.data["orders"], 0)
        self.assertNotRegex(
            json.dumps(self.data).lower(),
            r"save10|coupon_id|nonce|cookie|session|email|@|04524|postcode|address|cart.token|budget",
        )


if __name__ == "__main__":
    unittest.main()
