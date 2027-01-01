"""Check the recorded two-country WooCommerce trial without a live shop."""

import json
import unittest

from optional.woo.zones import REPORT


class ShippingZones(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(REPORT.read_bytes())
        cls.rows = cls.data["observations"]

    def test_both_settings_change_and_reset_independently(self):
        self.assertEqual(self.data["orders"], 0)
        self.assertEqual(self.data["initial"]["public"]["price"], 150000)
        self.assertEqual(len(self.rows), 30)
        for i, price in enumerate((99999, 100000, 100001, 109999, 110000, 110001)):
            block = self.rows[5 * i : 5 * i + 5]
            self.assertEqual(block[0], block[-1])
            states = []
            for row in block:
                view = row["public"]
                self.assertEqual(view["price"], price)
                self.assertIs(view["stock"], True)
                self.assertEqual(view["sku"], "UTC")
                states.append([view["zones"][c]["before_coupon"] for c in ("KR", "JP")])
            self.assertEqual(
                states,
                [
                    [False, False],
                    [False, True],
                    [True, True],
                    [True, False],
                    [False, False],
                ],
            )
        self.assertEqual(
            self.data["unavailable"], self.rows[-1]["public"] | {"stock": False}
        )

    def test_saved_rules_predict_each_fresh_rest_total(self):
        # Catch a cart or ruleset inadvertently shared between countries.
        for row in [self.data["initial"], *self.rows]:
            view = row["public"]
            self.assertEqual(set(view["zones"]), {"KR", "JP"})
            self.assertEqual(set(row["carts"]), {"KR", "JP"})
            for country, rule in view["zones"].items():
                cart = row["carts"][country]
                self.assertEqual((rule["fee"], rule["minimum"]), (15000, 100000))
                self.assertIsInstance(rule["before_coupon"], bool)
                self.assertEqual(cart["discount"], 10000)
                net = view["price"] - cart["discount"]
                basis = view["price"] if rule["before_coupon"] else net
                fee = 0 if basis >= rule["minimum"] else rule["fee"]
                self.assertEqual(
                    cart,
                    {
                        "status": "ready",
                        "sku": "UTC",
                        "currency": "KRW",
                        "decimals": 0,
                        "count": 1,
                        "coupon_applied": True,
                        "tax": 0,
                        "shipping": fee,
                        "discount": 10000,
                        "total": net + fee,
                    },
                )

    def test_checkout_threshold_controls(self):
        self.assertEqual(
            [
                [row["carts"][c]["total"] for c in ("KR", "JP")]
                for row in self.rows[5:10]
            ],
            [
                [105000, 105000],
                [105000, 90000],
                [90000, 90000],
                [90000, 105000],
                [105000, 105000],
            ],
        )
        for row in self.rows[:5]:
            self.assertTrue(
                all(cart["total"] == 104999 for cart in row["carts"].values())
            )
        for row in self.rows[20:25]:
            self.assertTrue(
                all(cart["total"] == 100000 for cart in row["carts"].values())
            )
        for row in self.rows[25:]:
            self.assertTrue(
                all(cart["total"] == 100001 for cart in row["carts"].values())
            )
