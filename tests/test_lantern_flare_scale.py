"""Price watch batch timing and fixed-cost sensitivity."""

import random
import unittest
from collections import Counter, defaultdict

from optional import lantern_flare_scale as s


class Batch(unittest.TestCase):
    def test_overlap(self):
        self.assertEqual(s.union([(1, 3), (1, 2), (2, 5), (10, 11)]), 5)
        self.assertEqual(s.union([]), 0)

    def test_direct_time_comparison(self):
        rng = random.Random(4242)
        for _ in range(100):
            items = []
            exact = set()
            aligned = set()
            for _ in range(50):
                t = rng.randrange(1000)
                n = rng.randrange(15)
                m = rng.randrange(15)
                items.append((t, n, m, t + 9999, False, ()))
                exact.update(t + 300 * (i + 1) for i in range(n))
                aligned.update(t - t % 300 + 300 * (i + 1) for i in range(m))
            result = s.batches(items)
            self.assertEqual(result["exact"], len(exact))
            self.assertEqual(result["aligned"], len(aligned))

    def test_batch_both_sides(self):
        items = [
            (20, 1, 2, 400, True, (350, 380)),
            (20, 2, 2, 400, True, (350, 380)),
            (25, 1, 1, 410, False, ()),
        ]
        self.assertEqual(
            s.batches(items),
            {"initial": 2, "exact": 3, "aligned": 2, "reads": 1, "drop": 2, "sent": 2},
        )

    def test_alignment_changes_coverage(self):
        data = defaultdict(list)
        counts = Counter()
        s.product(
            [(100, 0, 1, 100), (295, 0, 2, 95), (310, 0, 3, 96)],
            86500,
            "test",
            data,
            counts,
        )
        self.assertEqual(counts["exact_hit"], 0)
        self.assertEqual(counts["aligned_hit"], 1)
        self.assertEqual(data[1][0][2], 1)

    def test_expiry_not_in_batch(self):
        data = defaultdict(list)
        counts = Counter()
        s.product([(10, 0, 1, 100), (300, 0, 1, 95)], 86410, "test", data, counts)
        self.assertEqual(data[1][0][1:3], (0, 0))

    def test_limits(self):
        data = s.load()
        for factor in (10, 100):
            cutoff = s.setup_limit(data, factor, 1)
            if cutoff < 0:
                _, a, h = s.costs(data, 0, 1)
                self.assertLess(a / h, factor)
            else:
                _, a, h = s.costs(data, cutoff, 1)
                self.assertAlmostEqual(a / h, factor)
        with self.assertRaises(ValueError):
            s.costs(data, -1, 1)

    def test_paired_denominator_and_costs(self):
        data = s.load()
        original = s.f.combine(s.f.load())
        self.assertEqual(s.costs(data), (1593062000, 700788494, 22557401))
        self.assertEqual(data["aligned_hit"] - data["both"], 55)
        self.assertEqual(original["copies"]["first"] - data["both"], 105)
        self.assertEqual(
            original["coverage"]["opportunity"] - data["both"] - 55 - 105, 4
        )
        self.assertLess(s.setup_limit(data, 100, 1), 0)
        self.assertAlmostEqual(s.setup_limit(data, 10, 1), 4.195096, places=5)
