"""Check the sanitized HTTP captures independently of the optional live store."""

import json
import unittest

from optional import catch_renew_cartlink_native as study


class NativeCart(unittest.TestCase):
    def setUp(self):
        self.doc = json.loads(study.RAW.read_bytes())
        self.rows = self.doc["cases"]
        self.basket = json.loads(study.SECOND.read_bytes())

    def test_files(self):
        self.assertEqual(study.check()["sessions"], 27)

    def test_totals_and_saved_change(self):
        data = study.series(self.doc)
        self.assertEqual(len(data["total"]), 28)
        self.assertEqual(len(data["savedChanges"]), 9)
        for name in ("draft", "expiredCoupon", "after"):
            self.assertIn(name, data["savedChanges"])
        self.assertEqual(data["total"]["shippingPlusOne"], 100001)
        self.assertEqual(data["total"]["taxed"], 109500)

    def test_stock_false_positives(self):
        for name in ("out", "backorder"):
            r = self.rows[name]
            self.assertEqual(study.read(r), 100000)
            self.assertEqual(r["before"]["quantity"], 0)
            item = r["cart"]["items"][0]
            self.assertFalse(item["show_backorder_badge"])
            self.assertEqual(item["quantity_limits"]["maximum"], 9999)
            self.assertEqual(item["backorders_allowed"], name == "backorder")
            self.assertEqual(bool(r["cart"]["errors"]), name == "out")

    def test_preflight_tradeoff(self):
        data = study.compare(self.doc)
        plain, guard = data["direct"], data["public"]
        self.assertEqual((plain["cartGET"], guard["cartGET"]), (9, 4))
        self.assertEqual(
            guard["removedProductOrCoupon"], ["lateDraft", "expiredCoupon"]
        )
        self.assertEqual(len(plain["removedProductOrCoupon"]), 3)
        self.assertLess(plain["cartBytes"], guard["publicBytes"] + guard["cartBytes"])

    def test_inclusive_end(self):
        self.assertEqual(
            [
                study.read(self.rows[x])
                for x in ("before", "start", "inside", "atEnd", "after")
            ],
            [125000, 100000, 100000, 100000, 125000],
        )
        self.rows["atEnd"]["done"] += 1000
        with self.assertRaises(ValueError):
            study.series(self.doc)

    def test_multi_after_removal(self):
        self.assertEqual(
            list(study.multi(self.basket).values()),
            [135000, 110000, 110001, 100000, 100000],
        )
        self.basket["cases"]["otherRestored"]["cart"]["errors"] = []
        with self.assertRaises(ValueError):
            study.multi(self.basket)

    def test_shipping_membership(self):
        c = self.basket["cases"]["sale"]["cart"]
        c["shipping_rates"][0]["items"][0]["key"] = c["items"][1]["key"]
        with self.assertRaises(ValueError):
            study.multi(self.basket)

    def test_selected_method(self):
        r = self.rows["free"]
        r["cart"]["shipping_rates"][0]["shipping_rates"][0]["selected"] = True
        with self.assertRaises(ValueError):
            study.read(r)

    def test_tampered_fields(self):
        for name, field, value in [
            ("active", "total_price", "99999"),
            ("coupon", "total_discount", "0"),
            ("virtual", "total_shipping", "0"),
            ("taxed", "total_tax", "0"),
            ("active", "currency_minor_unit", False),
        ]:
            r = self.rows[name]
            t = r["cart"]["totals"]
            prev = t[field]
            t[field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                study.read(r)
            t[field] = prev

    def test_cart_after_draft(self):
        self.rows["draft"]["after"] = [1, 1, 0, 100000]
        with self.assertRaises(ValueError):
            study.series(self.doc)

    def test_unsafe_product(self):
        self.doc["comparison"]["public"]["backorder"]["public"]["product"][
            "is_on_backorder"
        ] = False
        with self.assertRaises(ValueError):
            study.compare(self.doc)

    def test_unread_session(self):
        self.doc["comparison"]["public"]["draft"]["after"] = [0, 0, 0, None]
        with self.assertRaises(ValueError):
            study.compare(self.doc)


if __name__ == "__main__":
    unittest.main()
