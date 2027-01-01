"""Verify request accounting and the electronics transfer with no archive."""

import unittest
from itertools import product

from optional import stow_transfer as stow


class Transfer(unittest.TestCase):
    def test_exhaustive_union_of_first_opportunities(self):
        for path in product((None, 8, 9, 10, 11), repeat=4):
            ledger = [(i, 0, 0, p) for i, p in enumerate(path) if p is not None]
            for high in (10, 11):
                schedules = stow.schedules(ledger, high)
                for mode, max_cap in (
                    ("plain", 11),
                    ("drop", high - 1),
                    ("five", 95 * high // 100),
                ):
                    for rank in (1, 2):
                        expected = set()
                        for cap in range(max_cap + 1):
                            eligible = [
                                t
                                for t, price in enumerate(path)
                                if price is not None and price <= cap
                            ]
                            expected.update(eligible[:rank])
                        self.assertEqual(expected, schedules[mode + str(rank)])

    def test_exclusions_and_prior_tariff(self):
        daily = [{} for _ in range(10)]
        daily[1] = {1: 1999, 2: 2000, 3: 0, 4: 900, 5: 600}
        daily[9] = {2: 1600}
        people = {9: {1: 3, 2: 3, 3: 3, 4: 1027, 5: 2}}
        # Repeated views only, no purchase or already eligible day-10 price.
        self.assertEqual(stow.enroll(people, daily)[0][1], [(1, 2136, 1999)])

    def test_markdown_precedes_shipping_classification(self):
        prices = [{1: 2100, 2: 0, 3: 1101}] * 68
        sale = stow.adjust(prices)
        self.assertEqual(
            [sale[t][1] for t in (27, 28, 55, 56)], [2100, 1890, 1890, 2100]
        )
        self.assertEqual(sale[28][3], 990)
        self.assertEqual(sale[28][2], 0)
        books = stow.basis.announcements(sale, 1, False, 0, 1)
        self.assertEqual(books[28][3], 2140)
        self.assertEqual(prices[28][1], 2100)

    def test_same_tick_two_owners_and_no_cancel(self):
        watches = [[(1, 3000, 3200), (2, 3000, 3200)], [(1, 3000, 3200)]]
        prices = [{1: 2700, 2: 2700}, {1: 2700}, {1: 2700, 2: 2700}]
        data = stow.score(watches, prices, {1: (3200,), 2: (3200,)}, set(), prices)
        self.assertEqual(data["counts"]["read_bundles"], 2)
        self.assertEqual(data["counts"]["reads"], 3)
        self.assertEqual(
            data["methods"]["drop2"],
            {
                "first": 3,
                "second": 3,
                "recovered": 3,
                "posts": 4,
                "attempts": 6,
                "bundles": 5,
            },
        )
        self.assertEqual(data["methods"]["drop1"]["recovered"], 0)

    def test_poll_ends_per_product(self):
        watches = [[(1, 2900, 3200), (2, 2800, 3200)]]
        prices = [{1: 2700, 2: 2770}, {2: 2770}, {2: 2700}, {}]
        result = stow.score(watches, prices, {1: (3200,), 2: (3200,)}, set(), prices)
        counts = result["counts"]
        self.assertEqual(
            (counts["learn"], counts["read_bundles"], counts["reads"]), (1, 3, 4)
        )
        self.assertEqual(counts["eligible"], 2)

    def test_counts_setup_and_break_even(self):
        data = stow.load()
        for name, first, second, rows, poll, push in (
            ("observed", 2, 1, 3, 34464, 189),
            ("markdown", 465, 390, 819, 22968, 2394),
        ):
            counts, recs = stow.totals(data, name, 10)
            self.assertEqual(
                (counts["pairs"], counts["users"], counts["products"], counts["prep"]),
                (598, 505, 554, 60),
            )
            self.assertEqual(counts["raw_drop"], 0)
            self.assertEqual((counts["eligible"], counts["again"]), (first, second))
            self.assertEqual(recs["drop2"]["bundles"], rows)
            for label, setup in (("cart", 1794), ("owner", 505), ("prior", 0)):
                self.assertEqual(push, 3 * (60 + first) + rows)
                costs = stow.costs(counts, recs, label, True)
                self.assertEqual(
                    (costs["poll"], costs["drop2"]), (poll + setup, push + setup)
                )
                direct = stow.costs(counts, recs, label, False)
                self.assertEqual(
                    direct["poll"],
                    counts["reads"] + 3 * (first + counts["learn"]) + setup,
                )
            r = stow.costs(counts, recs, "prior", True)
            for factor in (10, 100):
                n = stow.overhead(r, factor)
                self.assertGreaterEqual(poll + n, factor * (push + n))
                self.assertLess(poll + n + 1, factor * (push + n + 1))

    def test_full_sample_and_invalid_coverage(self):
        data = stow.load()
        self.assertEqual(data["data"], {"rows": 885129, "included": 754430})
        for name, first, second in (("observed", 18, 12), ("markdown", 4704, 3987)):
            counts, records = stow.totals(data, name, 100)
            self.assertEqual((counts["pairs"], counts["users"]), (6067, 5107))
            self.assertEqual(
                (records["five2"]["first"], records["five2"]["second"]), (first, second)
            )
        first_block = next(iter(data["windows"].values()))
        first_block["markdown"]["10"]["methods"]["drop2"]["second"] = 0
        with self.assertRaises(ValueError):
            stow.check(data)
