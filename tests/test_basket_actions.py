import hashlib
import json
import unittest
from collections import Counter
from itertools import product

from optional import basket_actions as a


class BasketActions(unittest.TestCase):
    def test_record(self):
        raw = a.RESULT.read_bytes()
        self.assertEqual(
            hashlib.sha256(raw).hexdigest(),
            "743b08064dfc4431e47b80c77fd387b91375731c5a197c4acf7da017c7b7ff22",
        )
        result = json.loads(raw)
        a.verify(result)
        self.assertEqual(raw, a.canonical(result))
        rows = result["2026-11-1000-drift"]
        self.assertEqual(rows["undo"]["including_setup"], 2388200)
        self.assertEqual(rows["informed"]["including_setup"], 308098)
        self.assertEqual(rows["possible"]["cheapest"], 11183)
        rows["informed"]["actions"] -= 1
        with self.assertRaises(ValueError):
            a.verify(result)

    def test_blind_screening(self):
        # Exactly the same allowed public input, different checkout outcomes.
        self.assertEqual(a.screening(1000, 1000, 899), (None, None))
        self.assertEqual(a.screening(1000, 1000, 950), (1, None))
        self.assertEqual(a.screening(1000, 1000, 1000), (0, None))
        self.assertEqual(a.screening(1200, 1000, 1100), (1, 1))
        for before, charge in [(True, (5, 1)), (False, (6, 0))]:
            truth = a.quotes(1000, 1000, before)
            modes = a.plans(1000, 1000, 950, truth, (4, 5, 6))
            self.assertEqual(modes[3], (5, 1))
            self.assertEqual(modes[4], charge)

    def test_caps_and_thresholds(self):
        for p, floor, before in product(range(1, 156), [10, 50, 100], [True, False]):
            pair = a.quotes(p, floor, before)
            for cap in {0, *pair, pair[0] - 1, pair[1] - 1, p}:
                results = a.plans(p, floor, cap, pair, (4, 5, 6))
                for name, (cost, take) in zip(a.NAMES, results, strict=True):
                    self.assertEqual(
                        take is not None and pair[take] <= cap, min(pair) <= cap
                    )
                    if take is None:
                        self.assertEqual(cost, 0)
                        continue
                    if name not in ("early", "possible"):
                        self.assertEqual(pair[take], min(pair))
                    if name == "informed":
                        self.assertEqual(cost, 4 + take)
                    if name == "undo":
                        self.assertEqual(cost, 6 - take)
                    if name == "two":
                        self.assertEqual(cost, 9)

    def test_shared_setup_and_gaps(self):
        shop = Counter({(1000, 0, 1000, 800, 750): 2})
        base = {"registration_batches": 1, "full_joint_batches": 4}
        rows = a.compute([shop], False, base)
        for row in rows.values():
            self.assertEqual(row["setup"], 13)
            self.assertEqual(row["first"], 2)
        self.assertEqual(rows["two"]["actions"], 36)
        self.assertEqual(rows["informed"]["including_setup"], 27)
        self.assertEqual(rows["joint"]["including_setup"], 17)
