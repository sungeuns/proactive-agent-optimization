"""Native stock and price observations, plus negative replay controls."""

import unittest
from copy import deepcopy

from optional import catch_renew_firststock_seller as study


class StockSeller(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = study.frozen()
        cls.check = study.check()

    def test_siblings_and_unexpired_baseline(self):
        old = self.check["previous"]
        new = self.check["current"]
        self.assertEqual((new["editions"], new["available"]), (128, 1051))
        self.assertEqual(old["commits"], 34)
        self.assertGreater(old["recheckedRows"], old["freshRows"])
        self.assertLess(old["recheckedRows"], new["recheckedRows"])
        self.assertEqual(new["freshRows"], new["available"])
        self.assertEqual(new["approved"], new["openCarts"])

    def test_no_fake_sale(self):
        step = self.raw["treatment"]["steps"][1]
        item = deepcopy(step["export"][0])
        self.assertEqual(item["stock"], "out")
        self.assertEqual(item["events"][-1], [2, "out", None])
        self.assertEqual(item["now"][2:4], [None, None])
        item["now"][2:4] = [95001, 5000]
        with self.assertRaises(ValueError):
            study.agent.validate(item)

    def test_native_error_even_with_200(self):
        trace = self.raw["treatment"]["steps"][1]["return"][0]
        self.assertEqual(trace[3], [200])
        self.assertEqual(trace[5][0][-1], study.OOS)
        self.assertEqual(trace[6], [])
        wrong = deepcopy(trace)
        wrong[5][0][-1] = []
        with self.assertRaises(ValueError):
            study.cart(wrong, "return", 0, trace[5][0][0], trace[5][0][2], None, False)

    def test_embargo_is_not_restock(self):
        controls = deepcopy(self.raw["controls"])
        step = controls["masked"]
        self.assertEqual([r["stock"] for r in step["export"]], ["unknown", "out", "in"])
        self.assertEqual(controls["products"][2][0], [95000, True])
        self.assertEqual(step["carts"][0][-1], [])
        self.assertEqual(step["carts"][0][5][0][-1], [])
        controls["ready"]["export"][0]["events"][1][1] = "out"
        with self.assertRaises(ValueError):
            study.controls(controls)

    def test_same_total_cannot_approve_unconfirmed_pair(self):
        controls = deepcopy(self.raw["controls"])
        trace = controls["price"]["carts"][0]
        self.assertEqual(trace[5][0], [94500, 0, 5500, 100000, []])
        self.assertEqual(trace[-1], [])
        trace[-1] = controls["ready"]["carts"][0][-1]
        with self.assertRaises(ValueError):
            study.controls(controls)

    def test_same_total_different_fee_coalesces(self):
        first = self.raw["treatment"]["steps"][0]["export"][1]
        second = self.raw["treatment"]["steps"][1]["export"][1]
        self.assertEqual(first["events"], second["events"])
        self.assertNotEqual(first["now"][2:4], second["now"][2:4])

    def test_all_gap_reason_counts(self):
        result = self.check["decisions"]
        self.assertEqual(result["pairs"], 81280)
        self.assertEqual(
            result["proofExact"],
            sum(result[k] for k in ("both", "discount", "restock")),
        )
        for mode in ("join", "endpoints"):
            self.assertEqual(
                result["proofExact"],
                sum(result[mode + k] for k in ("Exact", "Partial", "Miss")),
            )
            self.assertGreater(result[mode + "Partial"], 0)

    def test_dropped_events(self):
        first = deepcopy(self.raw["treatment"])
        first["steps"][1]["export"][0]["events"].pop()
        with self.assertRaises(ValueError):
            study.campaign(first, True)

    def test_expired_snapshot(self):
        late = self.raw["controls"]["late"]
        self.assertEqual(late["export"], [])
        for trace in late["carts"]:
            self.assertEqual(trace[-1], [])

    def test_bound(self):
        original = self.raw["treatment"]
        self.assertEqual(original["next"], [])
        self.assertEqual(original["after"], original["steps"][-1]["export"])
        self.assertEqual(original["orders"], [0])
