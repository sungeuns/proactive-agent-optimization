"""Offline regrade of two actual wall-clock runs. Never access an external desktop."""

import json
import unittest
from itertools import product

from optional.woo.screen import REPORT as SCREENS
from optional.woo.screen import decode, encode, inspect
from optional.woo.window import REPORT, SKUS, expected_dates, intervals


class WooTiming(unittest.TestCase):
    def test_sale_interval_and_price_actuals(self):
        for source in (REPORT, SCREENS):
            r = json.loads(source.read_bytes())
            start = r["start_epoch"]
            self.assertEqual(start % 60, 0)
            self.assertEqual(r["inputs"], intervals(start))
            self.assertEqual(r["stored"]["MINUTE"], expected_dates(start - 9 * 3600))
            self.assertEqual(r["stored"]["SECOND"], expected_dates(start))
            self.assertEqual(r["stored"]["UTC"], expected_dates(start))
            self.assertEqual(r["orders"], 0)
            self.assertLess(r["registered"], 0)
            first, last = r["scheduler"]
            self.assertTrue(10 <= first < 60 and last >= 70)
            for sku in SKUS:
                previous = None
                for name in ("early", "due", "running", "ended", "closed"):
                    sample = r["samples"][name][sku]
                    t = sample["elapsed"]
                    if previous is not None:
                        self.assertGreater(t, previous)
                    previous = t
                    self.assertTrue(
                        {
                            "early": t < 0,
                            "due": 0 < t < first,
                            "running": first <= t < 60,
                            "ended": 60 < t < last,
                            "closed": t >= last,
                        }[name]
                    )
                    expected = 90000 if sku != "MINUTE" and 0 < t < 60 else 140000
                    self.assertEqual(sample["total"], expected)
            self.assertEqual(r["inbox"]["verified_total"], 90000)
            self.assertEqual(r["final_receipts"], 7)
            cases = r["inbox"]["cases"]
            self.assertEqual(len(cases), 8)
            for style, reader, arm in product((0, 1), ("narrow", "broad"), ("a", "b")):
                key = f"{style}_{reader}_{arm}"
                row = cases[key]
                if key == "1_narrow_a":
                    self.assertEqual(
                        row, {"received": None, "guess": None, "decision": "withheld"}
                    )
                else:
                    self.assertEqual(row["decision"], "recorded")
                    self.assertEqual(row["guess"], 90000)
                    self.assertTrue(
                        r["samples"]["running"]["UTC"]["elapsed"]
                        <= row["received"]
                        <= r["inbox"]["elapsed"]
                        < 60
                    )

    def test_each_screen_grade_and_receipt(self):
        r = json.loads(SCREENS.read_bytes())
        self.assertEqual(set(r["inbox"]["cases"]), set(r["screens"]))
        for key, data in r["screens"].items():
            sample = data["samples"]
            score = inspect(sample)
            self.assertEqual(score, data["score"])
            self.assertTrue(score["coverage"])
            self.assertFalse(score["flags"])
            self.assertEqual(encode(decode(sample)), sample)
            received = r["inbox"]["cases"][key]["received"]
            if received is None:
                self.assertFalse(score["confirmed"])
                self.assertIsNone(data["requested_ms"])
                self.assertEqual(score["outcome"], "miss")
                self.assertEqual(score["counts"]["blank"], len(sample["ticks"]))
            else:
                self.assertTrue(score["confirmed"])
                self.assertEqual(len(score["brackets"]), 1)
                first = score["brackets"][0]
                self.assertEqual(first["state"], "exact")
                self.assertTrue(
                    0
                    <= received * 1000
                    <= data["requested_ms"]
                    <= first["by"]
                    <= first["last"]
                    < 60000
                )

    def test_unobserved_gaps_and_false_frames_are_not_successes(self):
        series = [
            [t, "exact" if t == 400 else "blank"] for t in range(-100, 60100, 100)
        ]
        self.assertTrue(inspect(encode(series))["confirmed"])
        self.assertFalse(inspect(encode(series[0:2] + series[3:]))["confirmed"])
        for invalid in ("unknown", "wrong", "blank"):
            self.assertFalse(
                inspect(encode(series[:5] + [[400, invalid]] + series[6:]))["confirmed"]
            )
        with self.assertRaises(ValueError):
            decode({"ticks": [0], "states": [[0, "blank"], [0, "exact"]]})
