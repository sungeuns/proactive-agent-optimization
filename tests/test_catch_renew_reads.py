"""Compare the bounded lookup with a separate unbounded traversal and exact costs."""

import itertools
import json
import unittest

from optional import catch_renew_reads as reads


class Lookups(unittest.TestCase):
    def test_every_pair_of_three_month_histories_at_all_budgets(self):
        marks = (None, (False, False), (True, False), (True, True))
        for values in itertools.product(marks, repeat=6):
            trace = []
            answers = []
            for key in (0, 1):
                for month in (12, 11, 10):
                    trace.append((key, month))
                    price = values[3 * key + 12 - month]
                    if price == (True, True):
                        answers.append((len(trace), key))
                    if price != (False, False):
                        break
            for cap in range(7):
                observed = []

                def read(item, month, observed=observed, values=values):
                    observed.append((item, month))
                    return values[3 * item + 12 - month]

                items, n = reads.search([0, 1], read, 2, cap)
                self.assertEqual(n, min(cap, len(trace)))
                self.assertEqual(observed, trace[:cap])
                self.assertEqual(items, [k for i, k in answers if i <= cap])

    def test_a_long_gap_can_hide_a_valid_later_candidate(self):
        def read(i, m):
            return None if i < 16 else (True, True)

        self.assertEqual(reads.search(range(17), read, 4, 16), ([], 16))
        self.assertEqual(reads.search(range(17), read, 4, 17), ([16], 17))

    def test_stop_when_filled_and_never_read_older_normal(self):
        def read(i, m):
            self.assertEqual(m, 12)
            return True, i > 0

        self.assertEqual(reads.search(range(100), read, 2, 80), ([1, 2], 3))
        self.assertEqual(reads.search(range(100), read, 0, 80), ([], 0))
        for bad in (-1, True, 1.0):
            with self.assertRaises(ValueError):
                reads.search([], read, 4, bad)
        with self.assertRaises(ValueError):
            reads.search([0], lambda *_: (False, True), 1, 1)

    def test_public_archives_and_sensitivity(self):
        doc = reads.run()
        self.assertEqual(
            doc,
            json.loads(
                reads.budget.FILE.with_name("catch-renew-reads.json").read_bytes()
            ),
        )
        self.assertEqual(
            doc["plan"],
            "39626240b2c2a14984f070663f15503391d13af9073dcf205ed282d6c80dfe6a",
        )
        for key, cost, hits in (("strict", 104, 28), ("alternate", 68, 40)):
            table = doc[key]
            self.assertEqual(len(table), 35)
            self.assertEqual(
                table["4/4"],
                {
                    "reads": cost,
                    "hits": hits,
                    "identical": 10,
                    "unknown": 0,
                    "missed": 0,
                },
            )
            self.assertEqual(table["1/4"]["missed"], 1)
        self.assertEqual(doc["strict"]["4/open"]["reads"], 1271)
        self.assertEqual(doc["alternate"]["4/open"]["reads"], 68)
        self.assertEqual(doc["strict"]["4/2"]["missed"], 4)
