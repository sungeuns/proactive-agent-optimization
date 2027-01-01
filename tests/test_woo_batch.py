"""Reconcile the saved Store API product reads without a CMS or network."""

import json
import unittest
from statistics import median

from optional.woo.batch import MODES, REPORT, panel, score, validate


def expected_pages(mode, products, watched):
    if mode == "single":
        return [[i] for i in watched]
    groups = [range(len(products))]
    if mode.endswith("include"):
        groups = [watched[i : i + 100] for i in range(0, len(watched), 100)]
    pages = []
    for group in groups:
        match = []
        for i in sorted(group):
            price, sale, stock = products[i]
            if mode.startswith("sale") and not sale:
                continue
            if mode.startswith("ceiling") and (price > 80000 or stock != "instock"):
                continue
            match.append(i)
        pages.extend([match[i : i + 100] for i in range(0, len(match), 100)] or [[]])
    return pages


class BatchReads(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.recorded = json.loads(REPORT.read_bytes())

    def test_every_response_and_local_watch_intersection(self):
        report = self.recorded
        self.assertEqual(report["versions"]["woocommerce"], "11.4.1")
        self.assertEqual(report["versions"]["wordpress"], "7.2")
        self.assertEqual(report["products_per_store"], 240)
        self.assertEqual(report["ceiling_krw"], 80000)
        self.assertEqual(set(report["stores"]), {"48", "160"})
        for count, store in report["stores"].items():
            products, order = panel(int(count))
            self.assertEqual(sum(sale for _, sale, _ in products), int(count))
            self.assertEqual(store["orders"], 0)
            self.assertEqual(set(store["watches"]), {"12", "101", "240"})
            for n, results in store["watches"].items():
                watched = order[: int(n)]
                targets = {
                    i
                    for i, (amount, _, stock) in enumerate(products)
                    if i in watched and stock == "instock" and amount <= 80000
                }
                flagged = {i for i in targets if products[i][1]}
                self.assertTrue(0 < len(flagged) < len(targets))
                self.assertEqual(set(results), set(MODES))
                for mode, outcome in results.items():
                    with self.subTest(sales=count, watches=n, mode=mode):
                        pages = expected_pages(mode, products, watched)
                        rows = [i for page in pages for i in page]
                        self.assertEqual(outcome["page_rows"], list(map(len, pages)))
                        self.assertEqual(outcome["returned_indices"], rows)
                        self.assertEqual(outcome["returned"], len(rows))
                        self.assertEqual(
                            outcome["unwatched"], len(set(rows) - set(watched))
                        )
                        self.assertEqual(outcome["requests"], len(pages))
                        self.assertEqual(outcome["eligible"], len(targets))
                        self.assertEqual(outcome["eligible_flagged"], len(flagged))
                        self.assertEqual(
                            outcome["missed"], len(targets.difference(rows))
                        )
                        self.assertEqual(outcome["missed_flagged"], 0)
                        self.assertEqual(
                            outcome["first_response_missed"],
                            len(targets.difference(pages[0])),
                        )
                        self.assertGreater(outcome["body_bytes"], len(rows))
                        times = outcome["times_us"]
                        self.assertEqual(len(times), 3)
                        self.assertTrue(all(t > 0 for t in times))
                        self.assertEqual(outcome["median_us"], median(times))

    def test_paginated_flagged_sales_and_inclusive_boundary(self):
        results = self.recorded["stores"]["160"]["watches"]["240"]
        sale = results["sale"]
        self.assertEqual(sale["page_rows"], [100, 60])
        self.assertGreater(sale["first_response_missed"], sale["missed"])
        products, _ = panel(160)
        hits = results["ceiling_include"]["returned_indices"]
        self.assertTrue(any(products[i][0] == 80000 for i in hits))
        self.assertFalse(any(products[i][0] == 80001 for i in hits))
        for state in ["outofstock", "onbackorder"]:
            blocked = {
                i for i, (v, _, s) in enumerate(products) if v <= 80000 and s == state
            }
            self.assertTrue(blocked)
            self.assertTrue(blocked.isdisjoint(hits))

    def test_reject_duplicates_and_truncated_bodies(self):
        products, watches = panel(48)
        for rows, counts in [([1, 1], [2]), ([0], [2]), ([240], [1]), ([], [])]:
            with self.assertRaises(ValueError):
                score(products, watches, rows, counts)

    def test_unexpected_public_values_cannot_silently_change_the_comparator(self):
        products, _ = panel(48)
        i = products.index((80000, False, "instock"))
        prices = {"currency_code": "KRW", "currency_minor_unit": 0, "price": "80000"}
        record = {
            "id": i + 10,
            "sku": f"OW-{i}",
            "prices": prices,
            "is_purchasable": True,
            "is_in_stock": True,
            "is_on_backorder": False,
            "on_sale": False,
        }
        reply = {"ids": list(range(10, 250)), "records": [record]}
        self.assertEqual(validate(reply, products), [i])
        for change in (
            {"sku": "OTHER"},
            {"prices": prices | {"price": "80001"}},
            {"prices": prices | {"currency_minor_unit": 2}},
            {"is_in_stock": False},
            {"is_on_backorder": True},
            {"on_sale": True},
        ):
            with self.assertRaises(ValueError):
                validate(reply | {"records": [record | change]}, products)
