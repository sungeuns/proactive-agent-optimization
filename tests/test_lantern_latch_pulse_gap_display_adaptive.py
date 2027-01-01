"""Offline policy checks on fresh paired sale windows and an early reversal."""

import unittest
from copy import deepcopy

from optional import lantern_latch_pulse_gap_display_adaptive as adaptive


class Adaptive(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = adaptive.read()
        cls.report = adaptive.grade(cls.doc)

    def test_boundaries_decided_before_emission(self):
        for left, want in ((-1, 0), (700, 0), (701, 570), (3630, 570), (3631, 3500)):
            self.assertEqual(adaptive.run.choose("A", left), 3500)
            self.assertEqual(adaptive.run.choose("B", left), want)

    def test_long_and_short_scores_differ_by_minimum(self):
        cases = self.report["cases"]
        for arm in "AB":
            self.assertEqual(cases["long"][arm]["3000"], "hit")
            self.assertEqual(cases["withdraw"][arm]["status"], "withdrawn")
            self.assertEqual(cases["withdraw"][arm]["ms"], 0)
        short = cases["short"]
        self.assertEqual((short["A"]["remaining"], short["B"]["remaining"]), (994, 994))
        self.assertEqual(short["A"]["420"], "miss")
        self.assertEqual(short["B"]["420"], "hit")
        self.assertEqual(short["B"]["3000"], "brief")
        self.assertEqual(self.report["panels"], 5)

    def test_unexpected_price_rise_not_credited(self):
        for arm in "AB":
            row = self.report["cases"]["surprise"][arm]
            self.assertGreater(row["remaining"], 11000)
            self.assertGreater(row["stale_ms"], 3000)
            self.assertEqual((row["420"], row["3000"]), ("stale", "stale"))

    def test_modified_decision_and_cart_are_rejected(self):
        for key in ("choice", "cart", "clock"):
            doc = deepcopy(self.doc)
            if key == "choice":
                doc["cases"][1]["choices"][1][2] = 3500
            elif key == "clock":
                doc["cases"][1]["choices"][1][1] -= 10000
            else:
                doc["cases"][3]["early_carts"]["SKU0000"][1]["total"] = 99000
            with self.subTest(key=key), self.assertRaises(ValueError):
                adaptive.grade(doc)
