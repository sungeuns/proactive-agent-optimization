"""Independent checks of one-check routing and verified recommendations."""

import json
import unittest
from hashlib import sha256
from itertools import product
from unittest.mock import patch

from optional import catch_renew_outbid_asin as study


class OutbidASIN(unittest.TestCase):
    def test_strict_improvement_and_one_check(self):
        case = study.report()
        study.review(case, ((90, 10), (100, 10)), ((88, 12), (91, 5)))
        study.check_case(case)
        memory = case["policy"]["memory"]
        self.assertEqual(memory["rejectedDespiteForecast"], 1)
        self.assertEqual(memory["miss"], 1)  # A matches the initial best, no retry
        self.assertEqual(memory["excessCents"], 4)
        self.assertEqual(case["switch"]["memory/B"]["-B"], 1)
        self.assertEqual(case["switch"]["memory/A"]["--"], 1)

        second = study.report()
        study.review(second, ((90, 10), (100, 10)), ((91, 8), (91, 10)))
        study.check_case(second)
        memory = second["policy"]["memory"]
        self.assertEqual(memory["predictedTie"], 1)
        self.assertEqual(memory["hitA"], 1)
        self.assertEqual(memory["savingCents"], 1)
        self.assertEqual(memory["hitDespiteForecast"], 1)

    def test_transfer_is_not_incremental(self):
        case = study.report()
        study.review(case, ((90, 10), (100, 10)), ((86, 1), (79, 10)))
        study.check_case(case)
        self.assertEqual(case["switch"]["memory/A"]["BA"], 1)
        self.assertEqual(case["policy"]["memory"]["hitExcessCents"], 2)
        self.assertEqual(case["policy"]["A"]["hitExcessCents"], 0)
        self.assertEqual(case["policy"]["A"]["hit"], case["policy"]["memory"]["hit"])

    def test_price_grid(self):
        case = study.report()
        for second, a, b, f, g in product(
            (8, 9), range(7, 12), range(7, 12), range(5), range(5)
        ):
            first = ((9, 1), (second, 2))
            now = ((a, f), (b, g))
            quotes = {
                "price": (a, b),
                "memory": (a + 1, b + 2),
                "A": (a + f, b + 2),
                "B": (a + 1, b + g),
                "both": (a + f, b + g),
                "coldA": (a + f, b),
                "coldB": (a, b + g),
            }
            for policy, prices in quotes.items():
                self.assertEqual(
                    study.quote(first, now, policy),
                    (prices.index(min(prices)), min(prices), len(set(prices)) == 1),
                )
            study.review(case, first, now)
        study.check_case(case)
        case["switch"]["memory/A"]["AB"] += 1
        with self.assertRaises(ValueError):
            study.check_case(case)

    def test_all_horizons_censor_the_entire_path(self):
        a, b = (90, 10, 1, 1), (100, 10, 1, 1)
        start = study.base.BLOCKS[0]
        full = {h: (h * 3600, {"a": a, "b": b}) for h in range(start, start + 8)}
        full[start + 1][1]["b"] = (100, 8, 1, 1)
        gap = dict(full)
        del gap[start + 6]
        with patch.object(study.base.archive, "products", return_value=(gap, full)):
            data = study.measure()
        for h in ("1", "3", "7"):
            row = data["cases"][h]["distinct"]
            study.check_case(row)
            self.assertEqual(row["population"]["pairs"], 1)
            self.assertEqual(row["population"]["feeChangedThenReturned"], int(h != "1"))

    def test_frozen_report(self):
        raw = study.OUT.read_bytes()
        self.assertEqual(sha256(raw).hexdigest(), study.PIN)
        result = json.loads(raw)
        study.validate(result)
        primary = study.combine(result["cases"]["7"].values())
        study.check_case(primary)
        self.assertEqual(
            [primary["policy"][k]["hit"] for k in study.MODES],
            [2146, 2322, 2322, 2330, 2330, 2120, 2270],
        )
        self.assertEqual(primary["switch"]["memory/B"]["-B"], 8)
        self.assertEqual(primary["switch"]["memory/A"]["BA"], 2)
        self.assertEqual(primary["population"]["feeOnlyOpportunity"], 12)
        result["cases"]["1"]["tied"]["policy"]["A"]["savingCents"] += 1
        with self.assertRaises(ValueError):
            study.validate(result)


if __name__ == "__main__":
    unittest.main()
