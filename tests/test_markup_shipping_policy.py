import json
import unittest
from itertools import product

from optional import markup_shipping_policy as replay


def row(unit, shipping):
    return {"sku": "sku", "unit": unit, "shipping": shipping, "total": unit + shipping}


class PolicyTests(unittest.TestCase):
    def test_alternative_policies(self):
        result = replay.report()
        self.assertEqual(
            json.loads(json.dumps(result)), json.loads(replay.OUT.read_bytes())
        )
        self.assertEqual(result["watches"], 24)
        policies = result["policies"]
        self.assertEqual(policies["first"]["hits"], 10)
        self.assertEqual(policies["registered_gap"]["hits"], 8)
        self.assertEqual(policies["reserve"]["hits"], 12)
        self.assertEqual(policies["reserve"]["first_hit"], 12)
        self.assertEqual(policies["reserve"]["checks"], 22)
        self.assertEqual(policies["second"]["hits"], 12)
        self.assertEqual(policies["last_known"]["hits"], 18)
        self.assertEqual(policies["last_known"]["first_hit"], 14)
        self.assertEqual(policies["current"]["first_hit"], 18)
        self.assertEqual(policies["one_won_high"]["hits"], 12)
        self.assertEqual(result["best_without_fee_or_horizon"], 14)
        groups = result["first_read_groups"]
        scores = [
            sum(
                r["second" if delay else "first"]
                for r, delay in zip(groups, moves, strict=True)
            )
            for moves in product((False, True), repeat=len(groups))
        ]
        self.assertEqual(max(scores), result["best_without_fee_or_horizon"])

    def test_first_response_can_be_identical_and_wrong_for_one_history(self):
        paired = [row(111000, 0), row(97500, 4000), row(97500, 2500)]
        short = [row(111000, 0), row(97500, 2500)]
        result = replay.compare([paired, short])
        self.assertEqual(len(result["first_read_groups"]), 1)
        self.assertEqual(result["best_without_fee_or_horizon"], 1)
        self.assertEqual(result["policies"]["current"]["hits"], 2)
        self.assertEqual(result["policies"]["one_read_old"]["hits"], 1)
        self.assertEqual(result["policies"]["second"]["hits"], 1)
        self.assertEqual(result["policies"]["last_known"]["hits"], 2)

    def test_no_future_price_in_decision(self):
        sale = [row(111000, 0), row(97500, 2500), row(97500, 4000)]
        self.assertEqual(replay.score(sale, "last_known")["hits"], 0)
        self.assertEqual(replay.score(sale, "current")["hits"], 1)
        self.assertEqual(replay.score(sale, "one_won_high")["checks"], 0)
        with self.assertRaises(ValueError):
            replay.score(sale, "future")
        with self.assertRaises(ValueError):
            replay.compare([sale + [row(97500, 0)]])
