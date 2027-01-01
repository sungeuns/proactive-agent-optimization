"""Adversarial order, changed-item fanout and two-observation coalescing."""

import unittest
from collections import Counter
from itertools import combinations, permutations, product

from optional import lantern_latch_batch as batch
from tools.sale_times import Invalid

DAY = 20251016


class Batches(unittest.TestCase):
    def test_order_extremes_exhaustive(self):
        for n in range(9):
            for count in range(n + 1):
                for slots in (1, 4):
                    available = [True] * count + [False] * (n - count)
                    hits = [sum(row) for row in combinations(available, min(n, slots))]
                    self.assertEqual(
                        batch.bounds(n, count, slots), (min(hits), max(hits))
                    )

    def test_partial_message_sizes_and_overflow_fallback(self):
        rows = [[1, 1, 9], [42, 8400, 24], [1024, 979, 901], [6, 890748, 912863]]
        costs = batch.resends(DAY, rows)
        lengths = [
            sum(len(batch.body(DAY, order[:i])) for i in range(1, len(rows) + 1))
            for order in permutations(rows)
        ]
        self.assertEqual(costs["resend_low"], min(lengths))
        self.assertEqual(costs["resend_high"], max(lengths))
        self.assertEqual(
            costs["single_bytes"], sum(len(batch.body(DAY, [r])) for r in rows)
        )
        c = Counter()
        batch.costs(c, "pairs", b"x" * 256, 3)
        batch.costs(c, "pairs", b"x" * 257, 4)
        self.assertEqual(c["pairs_fetch_256"], 1)
        self.assertEqual(c["pairs_deferred_256"], 4)
        self.assertEqual(c["pairs_fetch_512"], 0)

    def test_two_observations_and_unobserved_gaps(self):
        for a, b, c in product((0, 90, 95, 100), repeat=3):
            counts = Counter()
            batch.reconnect(counts, DAY, {11: [a, b, c]}, 2, {11: 95}, True)
            known = min(a, b, c) > 0
            fresh = known and ((a > 95 >= b and c <= 95) or (b > 95 >= c))
            self.assertEqual(counts["triples"], int(known))
            self.assertEqual(counts["hits"], int(fresh))
            self.assertEqual(counts["missed_by_last"], int(fresh and b == c))
            self.assertEqual(counts["missed_by_snapshot"], int(fresh and a <= 95))
        counts = Counter()
        batch.reconnect(counts, DAY, {11: [100, 95, 95]}, 2, {11: 95}, False)
        self.assertEqual(counts["all_hits"], 1)
        self.assertEqual(counts["windows"], 0)

    def test_seller_device_and_batch_boundaries(self):
        def sample(a, b, c):
            return [a, b, c] + [0] * 14

        data = batch.summarize(
            [
                {
                    1: sample(100, 95, 95),
                    2: sample(100, 100, 90),
                    3: sample(99, 110, 160),
                    4: sample(100, 0, 96),
                },
                {1: sample(200, 100, 100)},
            ],
            202510,
            15,
        )
        self.assertEqual(data["all"]["subscriptions"], 9)
        self.assertEqual(data["all"]["messages"], 5)
        self.assertEqual(data["all"]["batches"], 3)
        self.assertEqual(data["all"]["hits"], 3)
        self.assertEqual(data["drops"]["messages"], 3)
        self.assertEqual(data["two"]["all_hits"], 3)
        self.assertEqual(data["two"]["hits"], 2)
        self.assertEqual(data["two"]["last"], 1)

    def test_pinned_and_inconsistent_counts(self):
        data = batch.verify()
        totals = sum((Counter(x["all"]) for x in data.values()), Counter())
        self.assertEqual(
            (totals["hits"], totals["messages"], totals["batches"]),
            (38232, 146818, 25893),
        )
        self.assertEqual((totals["high_1"], totals["high_4"]), (16034, 33290))
        combined = sum((Counter(x["two"]) for x in data.values()), Counter())
        self.assertEqual(
            (combined["hits"], combined["last"], combined["snapshot"]),
            (27886, 16961, 26433),
        )
        data["2025-10"]["two"]["last"] += 1
        with self.assertRaises(Invalid):
            batch.validate(data)
