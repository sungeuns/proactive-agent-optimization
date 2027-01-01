"""Offline cross-check of continuous pixel samples, price changes and strict CSV grading."""

import unittest
from copy import deepcopy

from optional import lantern_latch_pulse_gap_display_full as full


class CompleteDisplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = full.read()
        cls.summary = full.grade(cls.doc)

    def test_pair_verdicts_and_short_displays(self):
        s = self.summary
        self.assertEqual((s["calls"], s["carts"], s["frames"]), (72, 74, 11080))
        self.assertEqual(s["max_gap_ms"], 39)
        self.assertEqual(s["visible_ms"], [536, 560])
        for name, group in s["comparisons"].items():
            for key in ("1", "420"):
                result = group[key]
                self.assertEqual(result["episodes"], 6)
                self.assertEqual(result["pairs"]["both"], 2 if name == "current" else 6)
                self.assertEqual(
                    result["pairs"]["only_B"], 4 if name == "current" else 0
                )
                for side in "AB":
                    row = result[side]
                    self.assertEqual(
                        (row["open"], row["gap"], row["unknown"]), (0, 0, 0)
                    )
            self.assertEqual(group["3000"]["pairs"]["neither"], 6)

    def test_original_unknown_and_new_confirmed(self):
        old = full.trace.inputs(full.trace.shop.read())
        new = full.inputs(self.doc)
        self.assertEqual(new[1].count(",4,4644,102000,1\n"), 2)
        self.assertIn("B,covered,,,2,4989,", new[2])
        self.assertEqual(new[2].count(",3371,3910,"), 2)
        previous, complete = full.trace.compare([(*data, 420) for data in (old, new)])
        self.assertEqual(previous["pairs"]["unresolved"], 2)
        self.assertEqual(complete["pairs"]["only_B"], 2)
        self.assertEqual(complete["arms"]["A"]["primary"]["miss"], 2)

    def test_cannot_backfill_missing_screen_or_omit_real_cart(self):
        for defect in ("gap", "late", "early", "unknown", "missing_price"):
            doc = deepcopy(self.doc)
            row = doc["cases"][0]
            panel = row["monitors"]["band_json"]
            samples = panel["samples"]
            if defect == "gap":
                del samples[120:150]
            elif defect == "late":
                panel["samples"] = samples[-20:]
            elif defect == "early":
                panel["samples"] = samples[:-60]
            elif defect == "unknown":
                samples[50][1] = "unknown"
            else:
                row["rise_carts"][full.shop.SKUS[0]][1]["total"] = 99000
            with self.subTest(defect=defect), self.assertRaises(ValueError):
                full.inspect(doc)

    def test_control_windows_and_matched_data(self):
        cases = ("ordinary", "extension", "deeper", "double_drop", "at_cap")
        batch = [(*full.inputs(self.doc, "format", k), 420) for k in cases]
        replies = full.trace.compare(batch)
        self.assertEqual([r["episodes"] for r in replies], [1, 0, 0, 1, 0])
        self.assertEqual([r["pairs"]["both"] for r in replies], [1, 0, 0, 1, 0])
        for row in replies:
            self.assertEqual(row["arms"]["A"], row["arms"]["B"])
