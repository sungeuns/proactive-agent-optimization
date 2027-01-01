"""Check HTTP thresholds with direct enumeration and both pinned experiments."""

import unittest

from optional import lantern_desk_scale as scale


class Cost(unittest.TestCase):
    def test_histogram_and_sampled_requests(self):
        sizes = scale.history.combine(scale.evidence())["sizes"]["now"]
        self.assertEqual(scale.totals(sizes, 1, 0), (16475, 66713, 133426, 32950))
        self.assertEqual(scale.totals(sizes, 50, 1), (90, 9218, 18796, 540))
        self.assertEqual(scale.totals(sizes, 50, 6), (90, 9218, 20596, 2340))
        self.assertEqual(scale.totals(sizes, 100, 6), (31, 5231, 11206, 806))

    def test_group_sizes_match_expanded_population(self):
        sizes = {"1": 2, "4": 3, "6": 1, "70": 2}
        for k in (0, 1, 6, None):
            for reg in (False, True):
                ns = [1, 1, 4, 4, 4, 6, 70, 70]
                extra = sum(4 * min(n, k if k is not None else n) for n in ns)
                shared = sum(1 + (1 if reg else n) for n in ns) + extra
                self.assertEqual(
                    scale.totals(sizes, 1, k, registration=reg),
                    (len(ns), sum(ns), 2 * sum(ns) + extra, shared),
                )

    def test_fixed_work_threshold_is_first_feasible_population(self):
        for factor in (2, 10, 100):
            for k in (0, 1, 6, 10):
                for opened in range(k + 1):
                    for stages in (1, 2):
                        fixed = 3 * k + opened
                        expected = next(
                            n
                            for n in range(max(1, k), 5000)
                            if stages * n + fixed >= factor * (stages + fixed)
                        )
                        self.assertEqual(
                            scale.minimum(factor, k, opened, stages=stages), expected
                        )

    def test_personal_work_retained_on_both_sides(self):
        for k in (0, 1, 6, 50):
            for n in (50, 100, 200, 500):
                for factor in (2, 10, 100):
                    possible = [
                        i
                        for i in range(k + 1)
                        if (2 * n + 3 * k + i) >= factor * (2 + 3 * k + i)
                    ]
                    self.assertEqual(
                        scale.opens_budget(n, 1, k, factor), max(possible, default=None)
                    )
        self.assertEqual(scale.opens_budget(9218, 90, 540, 10), 228)
        self.assertGreaterEqual(20056 + 228, 10 * (1800 + 228))
        self.assertLess(20056 + 229, 10 * (1800 + 229))

    def test_out_of_scope(self):
        for args in ((0, 0, 0), (True, 0, 0), (1, 2, 1), (1, 1, 2)):
            with self.assertRaises(ValueError):
                scale.count(*args)
        with self.assertRaises(ValueError):
            scale.minimum(10, 1, 0, stages=3)
        with self.assertRaises(ValueError):
            scale.opens_budget(1, 2, 1, 10)
