"""Independent offline checks of the real five-watch grouped client."""

import json
import unittest
from collections import Counter
from copy import deepcopy
from hashlib import sha256

from optional import refill_cli


class RefillCLI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw = refill_cli.OUT.read_bytes()
        if sha256(raw).hexdigest() != refill_cli.PIN:
            raise AssertionError("Expected the recorded grouped client")
        cls.data = json.loads(raw)
        cls.cases = cls.data["cases"]

    def test_unchanged_second_round_and_shared_stream(self):
        self.assertEqual(
            refill_cli.check(self.data),
            {
                "once": {"carts": 4, "reports": 2, "opens": 1},
                "retry": {"carts": 6, "reports": 4, "opens": 2},
                "restart": {"carts": 6, "reports": 4, "opens": 3},
            },
        )
        for name, trial in self.cases.items():
            sessions = trial["sessions"]
            self.assertEqual([n for s in sessions for n in s["sparse"]], [5, 0])
            self.assertTrue(all(s["peak"] == 1 for s in sessions))
            rounds = [step for s in sessions for step in s["received"]]
            self.assertEqual(rounds.count(1), 2 if name == "restart" else 1)
            self.assertEqual(rounds.count(2), 0 if name == "once" else 1)
        self.assertEqual(self.data["orders"], 0)

    def test_rebuild_first_valid_reports_from_cart_receipts(self):
        for name, trial in self.cases.items():
            budget = 1 if name == "once" else 2
            prices = {"A0": 97000, "A1": 96000, "A2": 95000, "A3": 97000}
            charged = Counter()
            successes = {}
            for step, cart in trial["carts"]:
                sku = cart["sku"]
                self.assertNotIn(sku, successes)
                self.assertIn(sku, prices)
                self.assertEqual(cart["total"] - cart["shipping"], prices[sku])
                self.assertEqual(cart["total"], prices[sku] + 3000)
                self.assertEqual(cart["status"], "ready")
                self.assertLessEqual(cart["total"], 100000)
                charged[sku] += 1
                self.assertLessEqual(charged[sku], budget)
                self.assertEqual(step, charged[sku])
                if step == 1 and sku in ("A0", "A2"):
                    continue
                successes[sku] = [step, sku, cart["total"]]
            reports = [r for s in trial["sessions"] for r in s["reports"]]
            self.assertEqual(reports, list(successes.values()))
            self.assertEqual(len(reports), 2 * budget)
            final = trial["sessions"][-1]
            self.assertTrue(final["stopped"])
            for i, (used, closed, renew) in enumerate(final["slots"]):
                self.assertEqual(used, charged[f"A{i}"])
                self.assertTrue(closed)
                self.assertFalse(renew)

    def test_restart_preserves_budget_and_ignores_old_snapshot(self):
        old, new = self.cases["restart"]["sessions"]
        self.assertEqual(old["slots"], new["resumed"])
        self.assertEqual([slot[0] for slot in new["resumed"]], [1, 1, 1, 1, 0])
        self.assertEqual(new["received"], [1, 2])
        self.assertEqual(new["quotes"], [[2, "A0", "ok"], [2, "A2", "ok"]])
        self.assertEqual(self.cases["restart"]["carts"], self.cases["retry"]["carts"])
        self.assertEqual(
            old["reports"] + new["reports"],
            self.cases["retry"]["sessions"][0]["reports"],
        )

    def test_counterexamples_do_not_pass_validation(self):
        for key, bad in [
            ("peak", 2),
            ("opens", 4),
            ("sparse", [5, 5]),
            ("received", [1, 1]),
            ("stopped", False),
            ("slots", []),
            ("reports", [[1, "A2", 98000]]),
            ("quotes", [[1, "A4", "ok"]]),
        ]:
            with self.subTest(key=key):
                edited = deepcopy(self.data)
                edited["cases"]["retry"]["sessions"][0][key] = bad
                with self.assertRaises(ValueError):
                    refill_cli.check(edited)
        edited = deepcopy(self.data)
        edited["cases"]["restart"]["sessions"][1]["resumed"][0][0] = 0
        with self.assertRaises(ValueError):
            refill_cli.check(edited)
        edited = deepcopy(self.data)
        edited["cases"]["once"]["carts"][0][1]["total"] += 1
        with self.assertRaises(ValueError):
            refill_cli.check(edited)
