"""Independent stress checks for lost display replies and cold delivery."""

import unittest
from fractions import Fraction
from itertools import product

from optional import booth_timeout as testbed


class BoothTimeout(unittest.TestCase):
    def test_two_receipts_share_one_later_post_and_one_needs_another(self):
        users = [[(1, 100, 200), (2, 100, 200)]]
        books = {
            1: [(t, 0, 0, 99) for t in (0, 3, 4)],
            2: [(t, 0, 0, 100) for t in (1, 3)],
        }
        d = testbed.sample(users, books, {1: {0, 3, 4}, 2: {1, 3}})
        self.assertEqual(d["counts"]["before"], 3)
        self.assertEqual(d["keep"]["overlap"], {"2": 1, "1": 1})
        self.assertEqual(d["next"]["overlap"], {"2": 1})
        for q in (Fraction(0), Fraction(1, 3), Fraction(1)):
            for mode, post_sets in (
                ("keep", ({3, 4}, {3})),
                ("next", ({3}, {3})),
                ("duplicate", ({0}, {1})),
            ):
                exact = 0
                for a, b in product((0, 1), repeat=2):
                    mass = q ** (a + b) * (1 - q) ** (2 - a - b)
                    exact += mass * len(
                        (post_sets[0] if a else set()) | (post_sets[1] if b else set())
                    )
                self.assertEqual(testbed.expected(d[mode]["overlap"], q), exact)

    def test_same_time_confirmation_and_no_second_opportunity(self):
        users = [[(1, 100, 200), (2, 100, 200), (3, 100, 200)]]
        books = {
            1: [(0, 0, 0, 95)],
            2: [(0, 0, 0, 91), (1, 0, 0, 90)],
            3: [(1, 0, 0, 150)],
        }
        d = testbed.sample(users, books, {1: {0}, 2: {0, 1}, 3: {1}})
        self.assertEqual(
            d["counts"],
            {"first": 2, "second": 1, "posts": 2, "receipts": 1, "before": 2},
        )
        self.assertEqual(d["keep"]["overlap"], {})
        self.assertEqual(d["duplicate"]["overlap"], {"1": 1})

    def test_distinct_failure_boundaries(self):
        d = testbed.load()
        for rate, first, second, before, keep, dup in (
            (10, 465, 390, 2146, 2221, 2306),
            (100, 4704, 3987, 20462, 21179, 21949),
        ):
            trials = [testbed.stress(w, c, p) for _, w, c, p in testbed.rows(d, rate)]

            def summed(key, rows=trials):
                return tuple(map(sum, zip(*(r[key] for r in rows), strict=True)))

            self.assertEqual(summed("before_device"), (before, second, second))
            self.assertEqual(summed("missing_response"), (keep, first, first))
            self.assertEqual(summed("spent_unseen"), (keep, first, 0))
            self.assertEqual(summed("duplicate"), (dup, first, first))

    def test_thresholds_and_empirical_deadline_proxy(self):
        d = testbed.load()
        self.assertEqual(
            d["local"],
            {
                "n": 22,
                "range": [716, 834],
                "late": {"700": 22, "750": 18, "800": 12, "850": 0},
            },
        )
        for rate, minimum, worst in ((10, 6000, 57), (100, 7500, 722)):
            limits = []
            for _, w, c, p in testbed.rows(d, rate):
                block = w["next"]
                budget = p["slack"] / 10
                limit, safe = testbed.threshold(block, budget)
                self.assertLessEqual(
                    testbed.expected(block["overlap"], Fraction(limit, 10000)), budget
                )
                if limit < 10000:
                    self.assertGreater(
                        testbed.expected(block["overlap"], Fraction(limit + 1, 10000)),
                        budget,
                    )
                limits.append((limit, safe))
            self.assertEqual(min(limits), (minimum, worst))
            self.assertEqual(
                [v for _, _, v in testbed.deadlines(d, rate, "next")],
                [3 if rate == 10 else 4, 4, 5, 5],
            )
