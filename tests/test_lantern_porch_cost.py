"""Require matched post-change reads and comparable response body lengths."""

import unittest
from copy import deepcopy

from optional import lantern_porch_cost as study


class Cost(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = study.load()
        cls.pairs = study.check(cls.doc)

    def test_magnitude_by_encoding(self):
        for i, cart, page in (
            (0, 107648, 6529952),
            (1, 28576, 1759829),
            (2, 26104, 1494893),
            (3, 26056, 1465325),
        ):
            cost = study.summary(self.pairs, i)
            self.assertEqual([cost["cart"], cost["page"]], [cart, page])
            self.assertEqual(cost["ratio"], page / cart)
            self.assertGreater(cost["range"][0], 10)
            self.assertLess(cost["range"][1], 100)
            self.assertEqual(cost["qualified"], 8)
            self.assertLess(cost["combined_ratio"], 3)

    def test_threshold_and_additional_page(self):
        cost = study.summary(self.pairs)
        c, p, all_sizes = cost["cart"], cost["page"], cost["sorted"]
        self.assertEqual(len(all_sizes), 24)
        self.assertLessEqual(10 * (c + max(all_sizes)), p)
        self.assertGreater(10 * (c + sum(all_sizes[:2])), p)
        self.assertEqual(cost["qualified_bytes"], 498183)
        self.assertAlmostEqual(cost["always_adds_pct"], 1.74621, places=5)

    def reject(self, path, value):
        doc = deepcopy(self.doc)
        rec = doc["rows"][0]["pairs"][0]
        *steps, last = path.split(".")
        for k in steps:
            rec = rec[int(k) if k.isdigit() else k]
        rec[int(last) if last.isdigit() else last] = value
        with self.subTest(path=path), self.assertRaises(RuntimeError):
            study.check(doc)

    def test_mismatch(self):
        for path, value in (
            ("order", ["page", "cart"]),
            ("opened.page.sizes.0", 1),
            ("opened.page.response.same", False),
            ("opened.page.response.calls.1.total", "297702"),
            ("opened.cart.sizes.2", True),
            ("opened.cart.sizes", [1, 3]),
            ("opened.cart.destination", False),
            ("opened.cart.response.totals.0", 0),
            ("opened.cart.response.lines.0.2", 1),
            ("opened.cart.response.audit.counts.orders", 1),
            ("first.cart.after.totals.3", 0),
        ):
            self.reject(path, value)

    def test_pair_missing(self):
        doc = deepcopy(self.doc)
        doc["rows"][3]["pairs"].pop()
        with self.assertRaises(RuntimeError):
            study.check(doc)
