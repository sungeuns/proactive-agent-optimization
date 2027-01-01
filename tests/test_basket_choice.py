import json
import unittest
from pathlib import Path

from tools import basket_choice as solver

EXAMPLES = Path(__file__).resolve().parents[1] / "examples/basket"


def data(name="offer"):
    return json.loads((EXAMPLES / (name + ".json")).read_bytes())


class BasketChoice(unittest.TestCase):
    def test_real_disposable_carts(self):
        common = solver.compare(data())
        self.assertEqual(common["confirmed_choice"], "plain")
        self.assertEqual(common["coupon_effect_krw"], 5000)
        self.assertTrue(common["on_target"])
        stale = solver.compare(data("stale"))
        self.assertEqual(stale["verified"], common["verified"])
        self.assertEqual(stale["estimated_choice"], "use")
        self.assertEqual(stale["confirmed_choice"], "plain")

    def test_honor_constraints_and_ties(self):
        a = solver.compare(data("required"))
        b = solver.compare(data("never"))
        self.assertFalse(a["on_target"])
        self.assertEqual(a["verified"], {"use": 105000})
        self.assertTrue(b["on_target"])
        self.assertEqual(b["verified"], {"plain": 100000})
        self.assertIsNone(b["coupon_effect_krw"])
        self.assertEqual(
            solver.choose({"plain": 50000, "use": 50000}, "either"), "plain"
        )

    def test_invalid_cart_and_assumptions(self):
        for f, v in [
            ("status", "rejected"),
            ("sku", "OTHER"),
            ("count", True),
            ("currency", "JPY"),
            ("decimals", 2),
            ("total", 99999),
            ("errors", []),
            ("tax", True),
            ("shipping", -1),
            ("coupon_applied", 1),
            ("discount", True),
        ]:
            o = data()
            o["quotes"][0][f] = v
            with self.subTest(f=f), self.assertRaises(ValueError):
                solver.compare(o)
        for f, v in [
            ("limit", True),
            ("price", 10000),
            ("choice", "auto"),
            ("terms", {}),
            ("discount", 0),
            ("discount", -1),
            ("quotes", []),
            ("customer", {}),
        ]:
            with self.assertRaises(ValueError):
                solver.compare(data() | {f: v})
        with self.assertRaises(ValueError):
            solver.unique([("price", 1), ("price", 1)])
        with self.assertRaises(ValueError):
            solver.compare(data() | {"choice": "required"})
        o = data()
        o["quotes"][1] = o["quotes"][0]
        with self.assertRaises(ValueError):
            solver.compare(o)

    def test_integer_boundary_grid(self):
        for p in range(2, 13):
            for d in range(1, p):
                for threshold in range(14):
                    for fee in range(14):
                        for before in (True, False):
                            a = solver.estimate(
                                p,
                                d,
                                {
                                    "minimum": threshold,
                                    "fee": fee,
                                    "before_coupon": before,
                                },
                            )
                            self.assertEqual(a["plain"], p + (p < threshold) * fee)
                            penalty = (
                                fee if not before and p - d < threshold <= p else 0
                            )
                            self.assertEqual(a["use"] - a["plain"], penalty - d)
                            self.assertEqual(
                                solver.choose(a, "either"),
                                "use" if penalty < d else "plain",
                            )
