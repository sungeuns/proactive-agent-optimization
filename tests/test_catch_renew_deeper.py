import json
import unittest

from optional import catch_renew_deeper as study


def row(branch, price):
    return json.dumps(
        {
            "store": branch,
            "productId": 7,
            "price": price,
            "inStoreAvailabilityInfo": None,
            "isAvailable": True,
            "multiBuyPriceInfo": None,
            "memberPriceInfo": None,
            "promotionInfo": None,
            "wasPrice": None,
        }
    )


class Suffix(unittest.TestCase):
    def test_same_id_by_store(self):
        rows = [row(1002, 10), row(1003, 4), row(1004, 20), row(1008, 25)]
        panels, _ = study.parse(rows, 2)
        self.assertNotIn(1003, panels)
        self.assertEqual([panels[k][7][0] for k in [1002, 1004, 1008]], [-10, -20, -25])
        panels, flags = study.parse([*rows, row(1004, 20), row(1003, 4)], 2)
        self.assertEqual(flags["duplicate"], 2)
        self.assertNotIn(7, panels[1004])

    def test_direction_and_absent(self):
        a = [{1: (2, None), 2: (-2, None), 3: (4, None)}]
        b = [{1: (-2, None), 2: (-5, None)}]
        self.assertEqual(
            study.overlap(a, b),
            {"matched": 2, "status": 1, "price": 1, "either": 2, "absent": 1},
        )

    def test_counts(self):
        d = study.verify()
        self.assertEqual(sum(r["rows"] - r["cut"] for r in d["inputs"]), 4893899)
        self.assertEqual(set(d["samples"]), {"1004", "1008", "1009"})
        for sample in d["samples"].values():
            b = sample["budgets"]
            self.assertLess(
                b["2"]["schedules"]["weekday"]["seller"]["hit"],
                b["3"]["schedules"]["direct"]["local"]["hit"],
            )
            self.assertEqual(
                b["10"]["schedules"]["uniform"]["seller"]["hit"],
                sample["counts"]["events"],
            )
