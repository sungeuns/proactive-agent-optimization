import json
import unittest
from datetime import date

from optional import lantern_history as lab


def event(qty, amount, *, code="002", branch="1", reward="3", minimum="NO_BODY"):
    details = {
        "itemcode": code,
        "minqty": qty,
        "discountedprice": amount,
        "rewardtype": reward,
        "itemtype": "1",
        "bisweighted": "0",
    }
    return ("A", branch, "1"), {
        "groups": json.dumps(
            {
                "group": {
                    "promotionitems": {"promotionitem": details},
                    "minpurchaseamount": minimum,
                }
            }
        )
    }


class LanternHistory(unittest.TestCase):
    def test_amount_is_not_quantity(self):
        result = lab.summarize([event("2", "4"), event("1.00", "7")], set())
        self.assertEqual(result["daily"]["products"], 1)
        for k in ("both", "lower_multi", "comparable_lower"):
            self.assertEqual(result["daily"][k], 1)
        self.assertEqual(result["daily"]["exact_qty_overlap"], 0)

    def test_different_type_and_tie(self):
        result = lab.summarize([event("2", "3", reward="10"), event("1", "3")], set())
        c = result["daily"]
        self.assertEqual(c["exact_qty_overlap"], 1)
        self.assertEqual(c["comparable"], 0)
        self.assertEqual(c["lower_multi"], 0)

    def test_stores_and_field_missingness(self):
        rows = [
            event("1", "2"),
            event("2", "1", branch="B"),
            event("NO_BODY", "9"),
            event("0.25", "1"),
            event("1", "0"),
        ]
        c = lab.summarize(rows, set())
        self.assertEqual(c["daily"]["both"], 0)
        self.assertEqual(c["daily"]["products"], 2)
        for k in ("amount_unknown", "amount_other", "without_amount"):
            self.assertEqual(c["audit"][k], 1)
        self.assertEqual(c["fields"]["minimum"]["blank"], 5)
        self.assertEqual(c["fields"]["club"]["absent"], 5)

    def test_group_amount_cannot_price_a_single_product(self):
        row = {
            "promotionitems": json.dumps(
                {"item": [{"itemcode": "002"}, {"itemcode": "003"}]}
            ),
            "minqty": "2",
            "discountedprice": "1.00",
            "clubs": '{"clubid":"0"}',
            "clubid": "''",
            "additionalrestrictions": '{"additionaliscoupon":"1"}',
        }
        c = lab.summarize(
            [(("A", "1", "2"), row), event("1", "7", minimum="20.00")], set()
        )
        self.assertEqual(c["daily"]["products"], 1)
        self.assertEqual(c["audit"]["group_code_days"], 2)
        self.assertEqual(c["audit"]["group_lower_than_one"], 1)
        self.assertEqual(c["daily"]["both"], 0)
        self.assertEqual(c["daily"]["minimum_on_one"], 1)
        self.assertEqual(c["fields"]["coupon"]["positive"], 1)
        self.assertEqual(c["fields"]["club"]["zero"], 1)

    def test_series_has_no_backfill(self):
        seen = set()
        state = {}
        first = lab.summarize([event("1", "4")], seen, state, date(2026, 12, 1))
        again = lab.summarize([event("2", "4")], seen, state, date(2026, 12, 2))
        gap = lab.summarize([event("1", "3")], seen, state, date(2026, 12, 4))
        self.assertEqual(first["first"]["products"], 1)
        self.assertEqual(again["first"]["products"], 0)
        self.assertEqual(again["shifts"]["same_min_lost"], 1)
        self.assertEqual(gap["shifts"]["pairs"], 0)

    def test_conditions_same_numeric_and_lower(self):
        transitions = lab.compare(
            {"a": (15, 15), "b": (10, 10), "c": (8, None), "d": (9, 9)},
            {"a": (14, 14), "b": (8, 10), "c": (4, None), "d": (6, 6)},
        )
        self.assertEqual(transitions["drop"], 4)
        self.assertEqual(transitions["drop_one_before"], 3)
        self.assertEqual(transitions["drop_only_multi"], 2)
        self.assertEqual(transitions["drop_only_multi_after_one"], 1)
        self.assertEqual(transitions["drop_single_falls"], 2)

    def test_ambiguous_json(self):
        for raw in (
            "unknown",
            '{"promotionitem":{},"promotionitem":{"itemcode":"1"}}',
            '{"promotionitem":[{}]}',
            '{"group":null}',
        ):
            self.assertIsNone(lab.decode(raw))

    def test_archived_counts_and_provenance(self):
        data = lab.load()
        c = data["combined"]
        self.assertEqual(c["daily"]["products"], 455845)
        self.assertEqual(c["shifts"]["drop_only_multi"], 119)
        self.assertEqual(c["fields"]["club"]["positive"], 0)
        data["sellers"]["bareket"]["fields"]["club"]["zero"] += 1
        with self.assertRaises(ValueError):
            lab.check(data)
