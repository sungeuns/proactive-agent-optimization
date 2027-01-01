"""Recheck both actual display durations against merchant totals and clocks."""

import unittest
from copy import deepcopy

from optional import lantern_latch_pulse_gap_display_dwell as dwell


class Dwell(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = dwell.read()
        cls.result = dwell.grade(cls.doc)

    def test_same_long_opportunity_different_display_duration(self):
        for key, count in (("one", 1), ("two", 2)):
            row = self.result["cases"][key]
            self.assertGreater(row["window_ms"], 6000)
            self.assertEqual(row["episodes"], count)
            self.assertEqual(row["3000"], {"A": 0, "B": count})
            self.assertEqual(row["3000_unknown"], {"A": 0, "B": 0})
            self.assertTrue(all(420 <= ms < 600 for ms in row["screens"]["A"]["ms"]))
            self.assertTrue(all(ms >= 3000 for ms in row["screens"]["B"]["ms"]))
        one = self.result["cases"]["one"]
        self.assertEqual(one["screens"]["A"]["unclassified"], 1)
        self.assertEqual(one["420_unknown"], {"A": 1, "B": 0})
        self.assertEqual(dwell.inputs(self.doc, "one")[2].count("A,covered"), 2)

    def test_short_sale_rejects_long_display_and_withdrawal_stays_silent(self):
        short = self.result["cases"]["short"]
        self.assertLess(short["window_ms"], 2000)
        self.assertEqual(short["420"], {"A": 1, "B": 0})
        self.assertEqual(short["3000"], {"A": 0, "B": 0})
        self.assertEqual(short["screens"]["B"]["status"], "expired")
        self.assertEqual(self.result["panels"], 5)
        for arm in self.result["cases"]["withdraw"]["screens"].values():
            self.assertEqual((arm["status"], arm["ms"]), ("withdrawn", []))
        with self.assertRaises(ValueError):
            dwell.inputs(self.doc, "withdraw")

    def test_portable_three_csv_comparisons(self):
        long, short = dwell.trace.compare(
            [
                (*dwell.inputs(self.doc, "both"), 3000),
                (*dwell.inputs(self.doc, "short"), 420),
            ]
        )
        self.assertEqual(long["pairs"]["only_B"], 2)
        self.assertEqual(short["pairs"]["only_A"], 1)
        self.assertEqual(short["arms"]["B"]["primary"]["miss"], 1)

    def test_rejects_unconfirmed_late_price_and_tampered_receipts(self):
        for key in ("later", "cart", "retry", "deadline"):
            doc = deepcopy(self.doc)
            row = doc["cases"][0]
            if key == "later":
                row["later"][dwell.shop.SKUS[0]][1]["total"] += 1
            elif key == "cart":
                row["rise_carts"][dwell.shop.SKUS[0]][1]["stock"] = False
            elif key == "retry":
                panel = row["screens"]["B"]
                panel["retry"][1] = panel["first"][1]
            else:
                row["final"][1]["until"] += 1
            with self.subTest(key=key), self.assertRaises(ValueError):
                dwell.grade(doc)
