"""Synthetic eligibility and aggregate checks, no original data required."""

import hashlib
import json
import unittest
from itertools import combinations, product

from optional import relaytime_source as source


def sample():
    d = source.FIRST
    return {
        "campaign_descriptions": [
            ("a", "Type B", d, d + 1),
            ("b", "Type C", d + 1, d + 2),
        ],
        "campaigns": [("a", 1), ("a", 2), ("b", 2), ("b", 3)],
        "coupons": [("x", "p", "a"), ("x", "p", "a"), ("x", "p", "b")],
        "coupon_redemptions": [],
    }


class RelaySource(unittest.TestCase):
    def test_union_and_separate(self):
        data = sample()
        merged = source.measure(data, "full_bc", True)
        separate = source.measure(data, "full_bc", False)
        self.assertEqual(merged["total"]["assigned"], 7)
        self.assertEqual(merged["overlap"]["product_days"], 0)
        self.assertEqual(separate["overlap"]["product_days"], 1)
        self.assertEqual(separate["overlap"]["multiple"], 1)
        self.assertEqual(separate["overlap"]["groups"], 3)
        self.assertEqual(separate["overlap"]["single_code_miss"], 1)
        self.assertEqual(source.measure(data, "exclude_last", False)["overlap_days"], 0)

    def test_used_effective_next_day_across_products(self):
        data = sample()
        data["coupons"] = [(u, p, "a") for u in "xy" for p in "pq"] + [("z", "r", "b")]
        data["coupon_redemptions"] = [(1, "x", "a", source.FIRST)] * 2
        r = source.measure(data, "remove_used", True)["overlap"]
        self.assertEqual((r["assigned"], r["multiple"], r["split"]), (8, 6, 2))
        self.assertEqual(
            (r["single_code_miss"], r["single_worst"], r["pair_worst"]), (0, 2, 0)
        )

    def test_boundary_and_unknown_pool(self):
        data = sample()
        data["campaign_descriptions"] = [
            ("a", "Type A", source.FIRST, source.FIRST + 2),
            ("b", "Type C", source.FIRST - 4, source.FIRST),
        ]
        self.assertEqual(source.measure(data, "clip_bc", False)["days"], 1)
        self.assertEqual(source.measure(data, "pool_all", False)["overlap_days"], 1)

    def test_exhaustive_three_codes_three_households(self):
        for masks in product(range(8), repeat=3):
            if not any(masks):
                continue
            _, r = source.audience(masks)
            sets = [{c for c, m in enumerate(masks) if m & (1 << i)} for i in range(3)]
            sets = [s for s in sets if s]
            self.assertEqual(r["groups"], len(set(map(frozenset, sets))))
            self.assertEqual(r["multiple"], sum(len(s) > 1 for s in sets))
            for k, lo, hi in [
                (1, "single_code_miss", "single_worst"),
                (2, "pair_best", "pair_worst"),
            ]:
                misses = [
                    sum(s.isdisjoint(choice) for s in sets)
                    for choice in combinations(range(3), k)
                ]
                self.assertEqual((r[lo], r[hi]), (min(misses), max(misses)))

    def test_offline(self):
        raw = source.OUT.read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), source.PIN)
        report = source.verify(json.loads(raw))
        report["panels"]["full_bc"]["upc"]["overlap"]["two"] += 1
        with self.assertRaises(AssertionError):
            source.verify(report)
