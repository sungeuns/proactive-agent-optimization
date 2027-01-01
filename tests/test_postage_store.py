"""Offline checks on matched local updates, reversals and independent cart totals."""

import json
from hashlib import sha256
from unittest import TestCase

from optional import postage_store as p


class Rates(TestCase):
    def setUp(self):
        raw = p.OUT.read_bytes()
        self.assertEqual(sha256(raw).hexdigest(), p.PIN)
        self.data = json.loads(raw)
        self.one = self.data["scenes"]["threshold"]

    def test_capture(self):
        self.assertIs(p.verify(self.data), self.data)
        self.assertEqual(len(self.data["scenes"]), 8)
        prices = [q["total"] for q in self.one["carts"]]
        self.assertEqual(prices, [99500, 102000, 101000])
        self.assertEqual(self.one["restored"][0]["total"], 102500)
        self.assertEqual(self.one["now"]["local"]["floor"], [0, 3000, 3000])

    def test_wrong_delivery_rule(self):
        self.one["now"]["local"]["settings"]["methods"][1]["settings"]["min_amount"][
            "value"
        ] = "99501"
        with self.assertRaises(ValueError):
            p.verify(self.data)

    def test_changed_catalog_cannot_be_treated_as_a_shipping_only_event(self):
        self.one["now"]["html"][1] = self.one["prior"]["html"][0]
        with self.assertRaises(ValueError):
            p.verify(self.data)

    def test_wrong_order(self):
        self.one["planMs"] = self.one["cartsMs"] + 1
        with self.assertRaises(ValueError):
            p.verify(self.data)

    def test_no_selected_method(self):
        self.one["carts"][0]["rates"][0][2] = False
        with self.assertRaises(ValueError):
            p.verify(self.data)

    def test_same_display_with_expired_real_cart(self):
        self.one["restored"][0] = self.one["carts"][0]
        with self.assertRaises(ValueError):
            p.verify(self.data)

    def test_price_but_no_purchase(self):
        self.one["carts"][0]["calculated"] = False
        with self.assertRaises(ValueError):
            p.verify(self.data)
