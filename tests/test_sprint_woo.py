import json
import unittest

from optional import sprint_woo as trial
from tools.sale_times import Invalid


class GuestReuse(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(trial.REPORT.read_bytes())
        self.results = trial.grade(self.data)

    def test_full_cost_and_window(self):
        for stores in self.results.values():
            for shop in stores:
                for arm in shop["series"]:
                    first, drop, reset, again = arm["batches"]
                    self.assertEqual((first["calls"], first["sent"]), (300, 17400))
                    self.assertEqual(arm["calls"], 600 if arm["reuse"] else 1200)
                    self.assertEqual(arm["sent"], 17400 if arm["reuse"] else 69600)
                    self.assertEqual(
                        arm["checks"], arm["either_window"] + arm["both_windows"]
                    )
                    self.assertIsNone(first["success"])
                    self.assertIsNone(reset["success"])
                    if arm["reuse"]:
                        self.assertGreater(arm["age_ms"][0], 0)
                    for sale in (drop, again):
                        self.assertEqual(
                            sale["success"] + sale["late_high"] + sale["late_low"], 100
                        )
                        self.assertEqual(sale["calls"], 100 if arm["reuse"] else 300)

    def test_shipping_counterexample(self):
        for shop, result in zip(
            self.data["stores"], self.results["baseline"], strict=True
        ):
            rows = shop["controls"]
            self.assertEqual(rows[2]["step"], "packing:off")
            self.assertEqual(rows[2]["fresh"]["values"], [97500, 4000, 0, 101500])
            self.assertEqual(rows[2]["prior"][0]["values"], trial.DEAL)
            score = result["controls"]
            self.assertGreater(score["false_high"], 0)
            self.assertGreater(score["false_low"], 0)
            self.assertEqual(score["repaired"], [2, 3])

    def test_guard_comparison(self):
        for shop in self.results["guard"]:
            self.assertEqual(shop["controls"]["wrong"], 0)
            self.assertEqual(shop["controls"]["repaired"], [0, 0])
        read = self.data["guard"]["stores"][0]["series"][0]["waves"][1]["rows"][0]
        read["seen"] = 0
        with self.assertRaises(Invalid):
            trial.grade(self.data)

    def test_expired_low_response(self):
        series = self.data["stores"][0]["series"][0]
        old = trial.summary(series)
        row = series["waves"][1]["rows"][0]
        self.assertLess(row["done"], trial.WINDOW)
        row["done"] = trial.WINDOW
        new = trial.summary(series)
        self.assertEqual(new["checks"], old["checks"] - 1)
        self.assertEqual(
            new["batches"][1]["late_low"], old["batches"][1]["late_low"] + 1
        )

    def test_unique_handles_and_consistent_amounts(self):
        wave = self.data["stores"][0]["series"][1]["waves"][1]
        wave["unique"] = [99]
        with self.assertRaises(Invalid):
            trial.grade(self.data)
        wave["unique"] = [100]
        wave["rows"][0]["values"][-1] += 1
        with self.assertRaises(Invalid):
            trial.grade(self.data)

    def test_no_token_fields(self):
        raw = trial.REPORT.read_bytes()
        for word in (
            b"token",
            b"nonce",
            b"challenge",
            b"address",
            b"postcode",
            b'"04524"',
            b"eyJ",
        ):
            self.assertFalse(word in raw, word)
        first = self.data["stores"][0]["series"][0]["waves"][0]["rows"][0]
        first["token"] = "forbidden"
        with self.assertRaises(Invalid):
            trial.grade(self.data)
