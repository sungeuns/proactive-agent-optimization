"""Synthetic tests for copy reading, repeated items and the pinned audit."""

import json
import unittest
from collections import Counter
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from optional import fold_source as s


def row(branch, sku, text, amount):
    return s.Row(("example", branch), sku, text, Decimal(amount))


class Copy(unittest.TestCase):
    def test_presence_does_not_mean_terminal_amount(self):
        got = s.paired("15 ml & <copy> ב - 2.50 ", Decimal("15.00"))
        self.assertEqual(got, s.Bin(2, True, "lower", True))
        stats = s.score({got: 4})
        self.assertEqual(stats["readers"]["last"]["lower"], 4)
        self.assertEqual(stats["readers"]["single"]["abstain"], 4)
        self.assertEqual(stats["readers"]["marked_end"]["lower"], 4)
        self.assertEqual(stats["no_equal_number"], 0)

    def test_decimal_boundaries_significant_digits_and_punctuation(self):
        for text in ("ב1.5", "ב 1.50", "ב - 1.50 \n", "ב-1.50"):
            self.assertEqual(
                s.paired(text, Decimal("1.500")), s.Bin(1, True, "same", True)
            )
        for text in ("ב1.500", "ב 1.50 ml", "1.5", "ב1,5", "ב\t--1.5"):
            self.assertFalse(s.paired(text, Decimal("1.5")).marked)
        self.assertEqual(
            s.paired("ב1,5", Decimal("1.5")), s.Bin(2, False, "higher", False)
        )

    def test_no_candidate_and_zero_abstain_even_if_marked(self):
        stats = s.score(
            Counter(s.paired(t, Decimal("1.5")) for t in ("", "—", "ב 0", "1.50 ב0"))
        )
        self.assertEqual(stats["tokens_0_1_many"], [2, 1, 1])
        self.assertEqual(stats["no_equal_number"], 3)
        self.assertEqual(stats["last_zero"], 2)
        self.assertTrue(all(r["abstain"] == 4 for r in stats["readers"].values()))

    def test_number_cannot_be_injected_by_added_field(self):
        self.assertEqual(
            s.paired("<img>\r\n</p><td>٨</td>", Decimal(8)),
            s.Bin(0, False, "absent", False),
        )

    def test_relative_gap_strict_in_both_directions(self):
        rows = [
            row("x", "sku", text, 100)
            for text in ("105", "95", "101", "90", "100", "50", "0")
        ]
        summary = s.breakdown(rows, set(), set())["exploratory_strict_gap_percent"]
        self.assertEqual(summary["higher"], [1, 0, 0, 0, 0])
        self.assertEqual(summary["lower"], [3, 2, 1, 1, 0])


class Panels(unittest.TestCase):
    def test_duplicate_branches_and_competing_promotions(self):
        rows = [
            row("a", "s1", "one 4", 4),
            row("b", "s1", "one 4", 4),
            row("b", "s1", "one 4", 3),
            row("b", "s2", "one 4", 3),
            row("a", "s3", "new 6", 6),
        ]
        r = s.breakdown(rows, {"one 4"}, {"s1", "s2", "s3"})
        self.assertEqual(r["paired_html_json_checked"], 5)
        self.assertEqual(r["connections"]["counts"]["no_equal_number"], 2)
        self.assertEqual(r["sku_copy_amount"]["counts"]["links"], 4)
        self.assertEqual(r["copy_amount"]["counts"]["links"], 3)
        self.assertEqual(r["new_copy"]["counts"]["links"], 1)
        self.assertEqual(r["new_copy_and_sku"]["counts"]["links"], 0)
        self.assertEqual(r["sku"], {"keys": 3, "all_missing": 1, "any_missing": 2})
        self.assertEqual(
            r["branch_sku"], {"keys": 4, "multiple_events": 1, "different_amounts": 1}
        )
        self.assertEqual(r, s.breakdown(rows[::-1], {"one 4"}, {"s1", "s2", "s3"}))
        for raw in ("one 4", "new 6", "s1", "s2", "s3"):
            self.assertNotIn(raw, json.dumps(r))

    def test_new_combination_not_mistaken_for_two_unseen_values(self):
        a = row("a", "s1", "x", 4)
        b = row("a", "s2", "y", 5)
        c = row("b", "s3", "z", 6)
        d = s.breakdown([a, b, c], {"y"}, {"s1"})
        self.assertEqual(d["new_copy"]["counts"]["links"], 2)
        self.assertEqual(d["new_copy_and_sku"]["counts"]["links"], 1)

    def test_quantities_activity_and_date_reset(self):
        units = s.Capture()
        units.clear()
        offers = {}
        for idx, (start, end, minimum) in enumerate(
            ((1, 2, "1"), (2, 3, "1.00"), (2, 3, "2"), (3, 4, "1"))
        ):
            item = {"itemcode": str(idx), "minqty": minimum, "discountedprice": "3.00"}
            units.add(
                {
                    "chainid": "x",
                    "storeid": "a",
                    "promotionid": str(idx),
                    "promotiondescription": str(idx) + " label",
                    "promotionitems": json.dumps({"promotionitem": item}),
                }
            )
            offers["x", "a", str(idx)] = SimpleNamespace(
                start=date(2026, 1, start), end=date(2026, 1, end)
            )
        rows, tally = s.extract(date(2026, 1, 2), offers, units)
        self.assertEqual(
            rows, [row("a", "1", "1 label", 3)._replace(branch=("x", "a"))]
        )
        self.assertEqual(tally, {"valid": 4, "active": 2, "eligible": 1})
        self.assertEqual(len(units.descriptions), 4)
        units.clear()
        self.assertFalse(units or units.words or units.descriptions or units.codes)

    def test_multiple_amounts_for_one_item_in_same_offer(self):
        raw = json.dumps(
            {
                "group": {
                    "promotionitems": {
                        "promotionitem": [
                            {
                                "itemcode": "101",
                                "minqty": "1",
                                "rewardtype": "1",
                                "discountedprice": "2.00",
                            },
                            {
                                "itemcode": "101",
                                "minqty": "1",
                                "rewardtype": "2",
                                "discountedprice": "3.00",
                            },
                            {
                                "itemcode": "102",
                                "minqty": "1",
                                "rewardtype": "1",
                                "discountedprice": "4.00",
                            },
                        ]
                    }
                }
            }
        )
        self.assertEqual(s.Capture.decode(raw), {"102": Decimal(4)})


class Archive(unittest.TestCase):
    def test_recount_without_raw_inputs(self):
        with patch.object(s.h, "read", side_effect=AssertionError):
            report = s.verify()
        expected = {
            "bareket": [(13148, 1042), (13315, 1031), (13357, 984)],
            "citymarketshops": [(762, 6), (821, 6), (778, 2)],
        }
        for seller, results in report["sellers"].items():
            for split, pair in zip(s.SPLITS, expected[seller], strict=True):
                got = results[split]["connections"]["counts"]
                self.assertEqual((got["links"], got["no_equal_number"]), pair)
                for reader in got["readers"].values():
                    self.assertEqual(sum(reader.values()), pair[0])

    def test_mutated_aggregate_fails_even_without_result_hash(self):
        for column in ("new_copy", "sku_copy_amount", "connections"):
            report = s.verify()
            report["sellers"]["bareket"]["comparison"][column]["counts"]["links"] += 1
            with self.assertRaises(ValueError):
                s.check(report)

    def test_impossible_bins_rejected(self):
        for invalid in (
            s.Bin(0, True, "absent", False),
            s.Bin(1, False, "same", False),
            s.Bin(0, False, "absent", True),
            s.Bin(1, True, "higher", True),
        ):
            with self.assertRaises(ValueError):
                s.score({invalid: 1})
