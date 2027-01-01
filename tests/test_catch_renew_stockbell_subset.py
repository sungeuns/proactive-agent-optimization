"""Small independent calendars and post-hoc condition sensitivity checks."""

import unittest
from copy import deepcopy
from itertools import product

from optional import catch_renew_stockbell_subset as sub


def product_row():
    return {
        "id": 1,
        "size": "one",
        "availabilityType": "InStoreAndOnline",
        "availability": True,
        "pricing": {
            "now": 2,
            "was": 3,
            "onlineSpecial": False,
            "promotionType": "SPECIAL",
            "unit": {"isWeighted": False, "quantity": 1},
        },
        "restrictions": {
            "liquorAgeRestrictionFlag": False,
            "tobaccoAgeRestrictionFlag": False,
            "restrictedByOrganisation": False,
            "promotionalLimit": 12,
            "retailLimit": 20,
        },
    }


class ConditionTests(unittest.TestCase):
    def test_separate_item_terms_order_caps_and_discount(self):
        row = product_row()
        self.assertEqual(sub.classify(row)[1], sub.Cell(sub.ON, 200, sub.TIERS))
        row["restrictions"]["retailLimit"] = 11
        self.assertEqual(sub.classify(row)[1].tiers, sub.TIERS[:4])
        row["restrictions"]["retailLimit"] = 0
        self.assertEqual(sub.classify(row)[1].tiers, sub.TIERS[:2])
        row["restrictions"]["retailLimit"] = True
        self.assertEqual(sub.classify(row)[1].tiers, sub.TIERS[:2])
        row = product_row()
        row["pricing"]["was"] = 2
        self.assertEqual(
            sub.classify(row)[1].tiers, ("all", "qualified", "one", "twelve")
        )
        row["pricing"]["memberPrice"] = 1
        self.assertEqual(sub.classify(row)[1].tiers, ("all",))

    def test_channels_and_prices_are_independent(self):
        row = product_row()
        row["availability"] = False
        self.assertEqual(sub.classify(row)[1], sub.Cell(sub.OFF, 200))
        row["availabilityType"] = "InStoreOnly"
        self.assertEqual(sub.classify(row)[1].state, sub.UNKNOWN)
        self.assertIsNone(sub.classify(row | {"size": ""}))
        row = product_row()
        row["pricing"] = None
        self.assertEqual(sub.classify(row)[1].state, sub.UNKNOWN)

    def test_before_requires_matching_conditions(self):
        r = sub.Replay()
        r.update({1: sub.Cell(sub.ON, 200, ("all",))})
        r.update({1: sub.Cell(sub.OFF, 150)})
        r.update({1: sub.Cell(sub.OFF, 190)})
        r.update({1: sub.Cell(sub.ON, 190, sub.TIERS)})
        self.assertEqual(r.out["all"]["same"], 1)
        self.assertEqual(r.out["all"]["belowBefore"], 1)
        self.assertEqual(r.out["oneSpecial"]["confirmed"], 1)
        self.assertEqual(r.out["oneSpecial"]["before"], 0)

    def test_an_empty_panel_does_not_prove_a_return(self):
        a = sub.Cell(sub.ON, 100, sub.TIERS)
        b = sub.Cell(sub.OFF, 0)
        r = sub.Replay()
        r.update({1: a, 2: b, 3: b})
        r.update({})
        day = r.update({1: a, 2: a, 4: a})
        self.assertEqual(day["confirmed"], 0)
        self.assertEqual(day["absent"], 2)
        self.assertEqual(day["empty"], 2)
        self.assertEqual(day["rememberOff"], 1)
        day = r.update({3: a})
        self.assertEqual((day["absent"], day["empty"], day["rememberOff"]), (1, 0, 1))

    def test_enumerate_firsts_missing_and_prior_eligibility(self):
        a = sub.Cell(sub.ON, 100, sub.TIERS)
        b = sub.Cell(sub.OFF, 100)
        unknown = sub.Cell(sub.UNKNOWN, 0)
        for trace in product((a, b, unknown, None), repeat=5):
            r = sub.Replay()
            counts = {
                "confirmed": 0,
                "before": 0,
                "unknown": 0,
                "absent": 0,
                "rememberOff": 0,
            }
            for i, point in enumerate(trace):
                r.update({1: point} if point else {})
                if point != a or not any(trace[:i]):
                    continue
                prior = trace[i - 1]
                if prior == b:
                    counts["confirmed"] += 1
                    j = i - 1
                    while j >= 0 and trace[j] == b:
                        j -= 1
                    counts["before"] += j >= 0 and trace[j] == a
                elif prior != a:
                    counts["unknown"] += 1
                    counts["absent"] += prior is None
                    counts["rememberOff"] += (
                        next((z for z in reversed(trace[:i]) if z in (a, b)), None) == b
                    )
            for key, num in counts.items():
                self.assertEqual(r.out["oneSpecial"][key], num)

    def test_fixed_empty_day_and_invalid_counts(self):
        doc = sub.read()
        days = doc["groups"]["colesDaily"]["days"]
        self.assertEqual(
            (days["2024-05-21"]["bytes"], days["2024-05-21"]["lines"]), (13, 0)
        )
        self.assertEqual(days["2024-05-22"]["empty"], 18993)
        bad = deepcopy(doc)
        bad["groups"]["colesDaily"]["counts"]["oneSpecial"]["sameBefore"] += 1
        with self.assertRaises(ValueError):
            sub.verify(bad)
