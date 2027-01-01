"""Recorded frame and ticket mutations for matched high-load checkouts."""

import unittest
from copy import deepcopy

from optional import lantern_latch_pulse_gap_window_overlap_batch_shop as trial


class Display(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = trial.read()
        cls.stats = trial.grade(cls.doc)

    def test_actual_matched_windows(self):
        doc = self.stats
        self.assertEqual((doc["carts"], doc["panels"], doc["frames"]), (94, 11, 13258))
        self.assertEqual((doc["unknown"], doc["max_gap_ms"]), (0, 28))
        for key, timely in (("open", 5), ("batch", 6)):
            counts = doc["methods"][key]
            self.assertEqual(
                (counts["valid"], counts["timely"], counts["unwanted"]), (6, timely, 0)
            )
            self.assertEqual(counts["empty"], 1)
            self.assertEqual(counts["withdrawn"], 1)
        self.assertEqual(doc["cases"]["last"]["open"]["status"], "late")
        self.assertEqual(doc["cases"]["last_again"]["open"]["status"], "ready")

    def test_proof_and_checkout_must_agree(self):
        def changed(name):
            doc = deepcopy(self.doc)
            row = doc["cases"][0]
            entry = row["results"]["open"]
            if name == "response":
                entry["responses"] = "0" * 64
            elif name == "stamp":
                entry["review"][1]["over_at"] -= 1
            elif name == "auth":
                row["view"]["consent"] = False
            elif name == "clock":
                row["view"]["start"] -= 2000
            elif name == "sku":
                entry["cart"][1]["sku"] = "SKU0001"
            elif name == "background":
                row["view"]["body"] = row["view"]["body"].replace("SKU0499", "SKU0500")
            elif name == "pixel":
                samples = row["screens"]["open"]["samples"]
                next(f for f in samples if f[1] == "SKU0000=99000")[1] = "SKU0001=99000"
            elif name == "order":
                row["position"] = 500
            else:
                late = doc["cases"][2]["results"]["open"]
                late["status"] = "ready"
            return doc

        for change in (
            "response",
            "stamp",
            "auth",
            "clock",
            "sku",
            "background",
            "pixel",
            "order",
            "late",
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                trial.grade(changed(change))
