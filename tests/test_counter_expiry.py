"""Shipping floors, scheduled expiry and later first hits."""

import json
import unittest
from itertools import product

from optional import counter_expiry as study


class Expiry(unittest.TestCase):
    def test_week_edges_and_end_of_discount(self):
        prices = [(24, 900), (28, 900), (32, 900)]
        self.assertEqual(study.observe(prices, 900, 250, "fixed"), (None, 3, 0))
        self.assertEqual(study.observe(prices, 900, 250, "delay"), (32, 3, 1))
        self.assertEqual(study.observe(prices, 900, 250, "expire"), (28, 2, 1))
        after = [(56, 900), (60, 900)]
        for method in ("delay", "expire"):
            self.assertEqual(study.observe(after, 900, 250, method), (None, 2, 1))
        self.assertEqual(study.observe(after, 900, 250, "current"), (None, 2, 0))

    def test_reference_across_boundaries(self):
        for t, p, cap, reduction in product(
            (27, 28, 31, 32, 55, 56, 59, 60),
            (0, 900, 1999, 2000, 2001),
            (899, 900, 1025, 1149, 1999, 2000, 2099, 2100, 2350),
            study.CUTS,
        ):
            sale = t in range(28, 56)
            shipping = (250 - reduction * sale) if p < 2000 else 0
            actual = p + shipping + (0 if sale else 100)
            expected = t if p and actual <= cap else None
            for method in ("current", "expire", "unit"):
                result = study.observe([(t, p)], cap, reduction, method)
                self.assertEqual(result[0], expected)
                self.assertEqual(result[1], 1)
                if result[0] is not None:
                    self.assertEqual(result[2], 1)

    def test_missed_and_late_are_separate(self):
        rows = [([(30, 100), (34, 100)], 150), ([(30, 100), (34, 0)], 150)]
        tally = study.compare(rows, 250)
        self.assertEqual(tally["delay"]["later"], 1)
        self.assertEqual(tally["delay"]["lost"], 1)
        self.assertEqual(tally["expire"]["on_time"], 2)
        self.assertEqual(tally["expire"]["requests"], 14)
        self.assertEqual(tally["fixed"]["lost"], 2)

    def test_reference_months(self):
        observed = json.loads(study.OUT.read_text())
        study.check(observed)
        self.assertEqual(study.total(observed, 0, "unit")["carts"], 71159)
        self.assertEqual(study.total(observed, 0, "current")["carts"], 896)
        for cut in study.CUTS:
            direct = study.total(observed, cut, "unit")
            best = study.total(observed, cut, "current")
            fallen = study.total(observed, cut, "expire")
            self.assertEqual(direct["on_time"], best["on_time"])
            self.assertEqual(direct["on_time"], fallen["on_time"])
        observed[study.MONTHS[0]]["250"]["expire"]["lost"] += 1
        with self.assertRaises(ValueError):
            study.check(observed)
