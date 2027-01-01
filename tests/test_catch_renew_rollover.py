"""Whole-second price transition. Offline receipts only, without a live store."""

import unittest
from copy import deepcopy

from optional import catch_renew_rollover as trial


class RolloverTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = trial.verify()

    def test_two_new_stores_and_complementary_assignments(self):
        a, b = self.data["runs"]
        for i in range(8):
            left = a["at"]["rows"][i]
            right = b["at"]["rows"][i]
            self.assertEqual({left[0], right[0]}, {120000, 95000 - 100 * i})
            self.assertTrue(left[2] and right[2])
            self.assertEqual(left[1], right[1])
            self.assertNotEqual(a["post"]["rows"][i][5], b["post"]["rows"][i][5])
        for result in trial.summary(self.data):
            self.assertEqual(result["sale_at_cutoff"], 8)
            self.assertEqual(result["regular_after"], 8)
            self.assertEqual(result["pending_writes"], 4)
            self.assertLess(result["last_sale_ms"], 1000)
            self.assertGreaterEqual(result["first_regular_ms"], 1000)

    def test_cart_fee_changes_when_unit_crosses_free_shipping_boundary(self):
        for record in self.data["runs"]:
            for i, discount in enumerate((95000, 94600)):
                for key in ("pre", "at"):
                    self.assertEqual(
                        record["carts"][key][i][3:], [discount, 4000, discount + 4000]
                    )
                self.assertEqual(record["carts"]["post"][i][3:], [120000, 0, 120000])

    def test_end_is_neither_new_sale_nor_regular_observation(self):
        def classify(left, right, on, unit):
            return trial.evidence(5000, left, right, 5000, on, unit, unit, 120000)

        self.assertEqual(classify(4500, 4999, True, 95000), "sale")
        self.assertEqual(classify(4999, 5000, True, 95000), "hold")
        self.assertEqual(classify(5000, 5000, True, 95000), "hold")
        self.assertEqual(classify(5000, 5999, False, 120000), "hold")
        self.assertEqual(classify(5999, 6000, False, 120000), "hold")
        self.assertEqual(classify(6000, 6001, False, 120000), "regular")
        self.assertEqual(classify(6000, 6001, True, 120000), "hold")
        self.assertEqual(classify(6000, 6001, False, 95000), "hold")

    def test_gate_rejects_renewal_missing_inconsistent_or_swapped_fields(self):
        inputs = [5000, 6100, 6150, 5000, False, 120000, 120000, 120000]
        for pos, value in (
            (0, 5001),
            (3, 12000),
            (4, 0),
            (5, 95000),
            (6, 95000),
            (2, 6099),
            (0, None),
            (1, True),
            (7, -1),
        ):
            args = inputs[:]
            args[pos] = value
            self.assertEqual(trial.evidence(*args), "hold")

    def test_corrupt_storage_filter_and_late_callback_records(self):
        for phase, pos, value in (
            ("at", 0, 95000),
            ("at", 1, 120000),
            ("at", 2, 1),
            ("at", 4, 95000),
            ("post", 1, 95000),
            ("batch", 5, True),
            ("stale", 2, False),
        ):
            changed = deepcopy(self.data)
            changed["runs"][0][phase]["rows"][0][pos] = value
            with self.assertRaises(ValueError):
                trial.validate(changed)

    def test_timing_and_side_effects(self):
        for key in ("after", "sessions", "renewal", "end"):
            row = deepcopy(self.data["runs"][0])
            row[key] += 1
            with self.assertRaises(ValueError):
                trial.check_run(row, 0)
        for field in ("pre", "at", "post"):
            row = deepcopy(self.data["runs"][0])
            row["carts"][field][0][2] = row["end"] + 15000
            with self.assertRaises(ValueError):
                trial.check_run(row, 0)

    def test_missing_or_crossing_scan_is_not_evidence(self):
        row = deepcopy(self.data["runs"][0])
        row["scan"]["steps"][0]["last"] = row["end"] + 1000
        with self.assertRaises(ValueError):
            trial.check_run(row, 0)
        row = deepcopy(self.data["runs"][0])
        row["scan"]["steps"].pop()
        with self.assertRaises(ValueError):
            trial.check_run(row, 0)
