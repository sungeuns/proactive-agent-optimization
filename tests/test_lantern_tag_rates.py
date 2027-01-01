"""Recheck shipping method identity, not only the numerical cart total."""

import unittest

from optional import lantern_tag_rates as lab


class RateSelection(unittest.TestCase):
    def setUp(self):
        self.doc = lab.load()
        self.rows = self.doc["rows"]

    def test_all_cards_and_totals(self):
        stats = lab.audit(self.doc)
        self.assertEqual(
            [stats["attr"][k] for k in ["pages", "cart_count", "raw", "gzip"]],
            [77, 20, 10936856, 1924115],
        )
        self.assertEqual(
            [stats["card"][k] for k in ["pages", "cart_count", "raw", "gzip"]],
            [77, 20, 131990, 59128],
        )
        self.assertEqual(stats["cart"]["cart_count"], 77)

    def test_callback_absent_and_zero(self):
        self.assertEqual(lab.selected(self.rows[16]["after"]), ("flat_rate", 0))
        self.assertIsNone(lab.selected(self.rows[26]["after"]))
        self.assertIsNone(lab.selected(self.rows[29]["after"]))
        self.assertEqual(lab.selected(self.rows[30]["after"]), ("free_shipping", 0))
        self.assertEqual(
            self.rows[29]["after"]["totals"], self.rows[30]["after"]["totals"]
        )

    def test_free_and_paid(self):
        for i, fee in [(27, 3000), (28, 0)]:
            self.assertEqual(lab.selected(self.rows[i]["after"])[1], fee)
            self.assertEqual(lab.selected(self.rows[i]["before"])[1], 0)

    def test_no_unique_selection(self):
        cart = self.rows[28]["after"]
        for chosen in (False, True):
            for rate in cart["packages"][0]["rates"]:
                rate["selected"] = chosen
            self.assertIsNone(lab.selected(cart))

    def test_malformed_rate(self):
        for key, value in [
            ("currency_code", "USD"),
            ("taxes", "100"),
            ("price", "0"),
            ("rate_id", "other:1"),
        ]:
            doc = lab.load()
            doc["rows"][0]["after"]["packages"][0]["rates"][0][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                lab.audit(doc)

    def test_missing_page_or_body(self):
        for key, value in [("card", ""), ("sizes", [])]:
            doc = lab.load()
            doc["rows"][0][key] = value
            with self.assertRaises(ValueError):
                lab.audit(doc)
