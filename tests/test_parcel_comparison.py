"""First-clock controls on the archived parcel trial."""

import json
import unittest
from copy import deepcopy

from optional import parcel_comparison as trial


class ParcelComparisonTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(trial.PATH.read_bytes())
        cls.scores = trial.score(cls.data)
        cls.methods = cls.scores["methods"]

    def test_reference(self):
        self.assertEqual(self.scores["eligible_first"], [1, 3, 6, 7, 10])
        self.assertEqual(self.scores["too_short"], [5])
        self.assertTrue(0 < self.scores["first_remaining_ms"]["5"] < 60000)
        self.assertEqual(self.scores["shown"], [[1, 3, 6, 10], [2, 7]])
        self.assertEqual(self.scores["eligible_first_shown_later"], [7])
        self.assertEqual(
            [
                self.scores[k]
                for k in (
                    "actual_public_gets",
                    "independent_cart_count",
                    "notifications",
                )
            ],
            [6, 48, [1, 1]],
        )

    def test_criteria(self):
        unit = self.methods["price_only"]
        self.assertEqual(unit["already_below_at_registration"], [3])
        self.assertEqual(unit["false"], [2, 4, 8, 11])
        self.assertEqual(unit["eligible"], [1, 6, 7, 10])
        self.assertEqual(unit["numeric_total_matches"], [10])
        self.assertEqual(self.methods["fixed_shipping"]["picked"], [4, 6, 7, 8, 10])
        self.assertEqual(self.methods["fixed_shipping"]["missed"], [1, 3])

    def test_comparable_budget(self):
        first = self.methods["public_once"]
        self.assertEqual(first, self.methods["current_rule"])
        self.assertEqual(first["false"], [4, 8])
        self.assertEqual(first["numeric_total_matches"], [1, 3, 6, 7, 10])
        self.assertEqual(first["total_and_deadline_matches"], [1, 3, 6, 10])
        self.assertEqual(
            self.methods["public_twice"], self.methods["current_rule_twice"]
        )
        self.assertEqual(self.methods["public_twice"]["false"], [])
        self.assertEqual(self.methods["public_twice"]["missed"], [7])

    def test_native_no_extension(self):
        row = deepcopy(self.data["traffic"][2]["rows"][0])
        del row["extensions"]
        self.assertEqual(trial.observation(row, "native", None), (101000, 101000, None))
        self.assertEqual(
            self.methods["native_without_deadlines"]["false"], [2, 4, 5, 8, 11]
        )

    def test_pairing_and_clock(self):
        changed = deepcopy(self.data)
        changed["traffic"][2]["rows"].reverse()
        changed["confirmed"].reverse()
        self.assertEqual(trial.score(changed), self.scores)
        for key in ("check", "id", "sku", "total"):
            changed = deepcopy(self.data)
            changed["traffic"][2]["rows"][0]["extensions"]["offerwatch-delivery"][
                key
            ] = 0
            with self.assertRaises(ValueError):
                trial.score(changed)
