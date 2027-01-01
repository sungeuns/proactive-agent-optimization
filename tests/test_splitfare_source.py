"""Offline checks on synthetic quotes and the regional evidence reader."""

import json
import unittest

from optional import splitfare_source as sf
from tools.sale_times import Invalid


def verified():
    return sf.verify(json.loads(sf.archive.read(sf.OUT, sf.PIN)))


class Splitfare(unittest.TestCase):
    def test_warehouse(self):
        data = verified()
        self.assertEqual(data["summary"]["base"]["best"], [94000, 100000, 100000])
        self.assertEqual(sum(map(len, data["woocommerce"]["scenes"].values())), 147)
        self.assertEqual(data["summary"]["tax"]["wrong_flat"], [0, 21])
        data["woocommerce"]["scenes"]["base"][0][-1] += 1
        with self.assertRaises(Invalid):
            sf.verify(data)

    def test_equal_cutoff_and_tie(self):
        self.assertEqual(sf.choose("base", sf.DISCOUNTS, 1), {0, 10000, 18000})
        rows = verified()["woocommerce"]["scenes"]["base"]
        totals = sf.table(rows, 1)
        self.assertEqual(totals[10000], totals[18000])
        self.assertEqual(sf.evaluate({0, 10000, 18000}, rows, [None])["missed"], 0)
        self.assertEqual(
            sf.evaluate({0, 10000, 18000}, rows, sf.DISCOUNTS[1:])["missed"], 2
        )

    def test_threshold_and_exception(self):
        data = verified()["summary"]
        for mode in ("lower", "exception"):
            row = data[mode]["compared"]
            self.assertEqual(
                row["base_two_each"]["exclude"],
                {"tested": 18, "missed": 10, "max_gap": 6000},
            )
            self.assertEqual(row["update_rule"]["exclude"]["missed"], 0)
        self.assertEqual(
            data["lower"]["compared"]["update_minimum"]["all"]["missed"], 0
        )
        self.assertEqual(
            data["exception"]["compared"]["update_minimum"]["all"]["missed"], 2
        )

    def test_full_matrix_two_per_group(self):
        for mode, rows in verified()["woocommerce"]["scenes"].items():
            keep = sf.choose(mode, sf.DISCOUNTS, 2, by_rule=True)
            for region in range(3):
                prices = sf.table(rows, region)
                for skip in [None, *sf.DISCOUNTS[1:]]:
                    winners = {
                        d
                        for d, v in prices.items()
                        if d != skip
                        and all(
                            v <= cost for other, cost in prices.items() if other != skip
                        )
                    }
                    self.assertTrue(keep & winners)

    def test_multiple_prices_and_regions_in_one_offer(self):
        def term(k):
            return f"<https://schema.org/{k}>".encode()

        def edge(s, k, v):
            return None, s, term(k), v

        graph = [
            (None, "p", sf.archive.web.TYPE, term("Product")),
            (None, "o", sf.archive.web.TYPE, term("Offer")),
            edge("p", "offers", "o"),
        ]
        for i in ("1", "2"):
            graph.extend(
                [
                    edge("o", "shippingDetails", "d" + i),
                    edge("d" + i, "shippingRate", "r" + i),
                    edge("d" + i, "shippingDestination", "s" + i),
                    edge("r" + i, "value", i),
                    edge("s" + i, "postalCode", i),
                ]
            )
        self.assertEqual(sf.scan_page(graph)["joint"], 0)
        graph.append(edge("d1", "eligibleTransactionVolume", "limit"))
        self.assertEqual(sf.scan_page(graph)["joint"], 1)
        graph[-1] = edge("unrelated", "eligibleTransactionVolume", "limit")
        self.assertEqual(sf.scan_page(graph)["joint"], 0)
