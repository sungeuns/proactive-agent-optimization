"""Sensitivity to end-date pooling and multiple shared checks."""

import hashlib
import json
import unittest
from itertools import combinations

from optional import catch_renew_counts as lab


class Pooling(unittest.TestCase):
    def test_archive(self):
        doc = json.loads(lab.FILE.read_bytes())
        self.assertEqual(hashlib.sha256(lab.encode(doc)).hexdigest(), lab.PIN)
        result = lab.report(doc)
        self.assertEqual(
            result["total"],
            {
                "all": 146358,
                "after": 132599,
                "two": 142472,
                "best1": 134964,
                "best2": 146102,
                "best3": 146333,
            },
        )
        self.assertEqual([result["unique"], result["ends"]], [94070, 119995])
        for k, v in doc.items():
            by_pair = [sum(n for _, n in tab) for tab in v["groups"]]
            self.assertLessEqual(v["by_item_market"], v["by_item_market_end"], k)
            self.assertGreaterEqual(
                v["by_item_market_end"], by_pair[0] + max(by_pair[1:]), k
            )
            self.assertLessEqual(v["by_item_market_end"], sum(by_pair), k)

    def test_two_distinct_endpoints(self):
        path = [(8, 10)] * 27
        path[9] = path[18] = (10, 10)
        result = lab.collect({tuple(path): 3})
        self.assertEqual(result["by_item_market"], 3)
        self.assertEqual(result["by_item_market_end"], 6)
        self.assertEqual([len(g) for g in result["groups"]], [1, 1, 1])

    def test_budget_upper_bound_by_direct_union(self):
        paths = [{9}, {8, 9, 10}, {7, 8}, {6}, {12}, {12, 9}, {10, 6}]
        masks = {sum(1 << (i - 5) for i in visits): 1 for visits in paths}
        result = lab.options(masks, 4, 13)
        self.assertEqual(result["two"], sum(bool(p & {9, 12}) for p in paths))
        for n in (1, 2, 3):
            best = max(
                sum(bool(set(points) & p) for p in paths)
                for points in combinations(range(5, 13), n)
            )
            self.assertEqual(result[f"best{n}"], best)
