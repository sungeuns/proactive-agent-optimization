import json
import unittest
from itertools import product

from optional import catch_ledger_sources as lab


class Sources(unittest.TestCase):
    def test_exhaustive_short_histories(self):
        for prices in product((100, 80, 60), repeat=7):
            actual = lab.classify_price([(v, 100) for v in prices], [45] * 6)
            starts = [
                i for i in range(1, 7) if prices[i - 1] == 100 and prices[i] < 100
            ]
            final = []
            for i in starts[1:]:
                j = i - 1
                while prices[j] == 100:
                    j -= 1
                final.append(prices[i] == prices[j])
            self.assertEqual(
                (actual["starts"], actual["later"], actual["same"]),
                (len(starts), len(final), sum(final)),
            )

    def test_list_and_gaps(self):
        panel = [(100, 100), (80, 100), (70, 100), (101, 101), (101, 101), (70, 101)]
        got = lab.classify_price(panel, [1, 1, 1, lab.MAX_GAP + 1, 1])
        self.assertEqual(
            (
                got["same"],
                got["same_opening"],
                got["same_both"],
                got["same_after_two_lists"],
                got["short"],
            ),
            (1, 0, 0, 1, 0),
        )
        self.assertEqual(lab.endpoints(panel, 2, 5)["reset"], 1)
        with self.assertRaises(ValueError):
            lab.classify_price([(0, 100)], [])

    def test_overlapping_and_tied_windows(self):
        result = lab.trace(
            [
                (1, 10, "a"),
                (2, 4, "b"),
                (2, 4, "c"),
                (9, 10, "d"),
                (11, 12, "e"),
                (14, 15, "f"),
            ],
            {"a": 6, "e": 12},
        )
        self.assertEqual(
            [
                result[k]
                for k in (
                    "same_window_extras",
                    "overlap",
                    "next_day",
                    "gap",
                    "after_use",
                    "used_again",
                )
            ],
            [1, 3, 1, 1, 3, 1],
        )

    def test_same_code_distinct_items(self):
        t = lab.coupons.FIRST
        data = {
            "campaign_descriptions": [
                ("a", "Type C", t, t + 1),
                ("b", "Type B", t + 2, t + 8),
            ],
            "campaigns": [("a", "x"), ("b", "x"), ("b", "y")],
            "coupon_redemptions": [("x", "q", "a", t + 1), ("x", "q", "b", t + 4)],
            "coupons": [
                ("q", "1", "a"),
                ("q", "2", "a"),
                ("q", "2", "b"),
                ("q", "2", "b"),
            ],
        }
        result = lab.coupon_study(data, True)
        self.assertEqual(result["assigned_product_code"]["rows"], 4)
        self.assertEqual(result["assigned_product_code"]["next_day"], 1)
        self.assertEqual(result["assigned_code"]["used_again"], 1)

    def test_frozen_evidence(self):
        data = json.loads(lab.FILE.read_bytes())
        lab.verify(data)
        self.assertEqual(
            data["coupon"]["full"]["assigned_product_code"]["later"], 29175
        )
        self.assertEqual(data["price"]["event_pairs_us"]["4_22"]["reset"], 7920)
        self.assertEqual(data["price"]["publisher_jp"]["reset_both"], 1)
        data["price"]["regions"]["de"]["same"] += 1
        with self.assertRaises(ValueError):
            lab.verify(data)
