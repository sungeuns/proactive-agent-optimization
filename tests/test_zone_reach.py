"""Only aggregate counts may leave the in-memory comparison."""

import unittest
from types import SimpleNamespace

from optional import zone_reach as z


class Reach(unittest.TestCase):
    def test_counts_products_once_even_when_prices_and_buyers_vary(self):
        rows = [
            SimpleNamespace(seller="store", buyer=buyer, product=i, price=j)
            for buyer in range(2)
            for i in range(19)
            for j in range(2)
        ]
        rows.append(SimpleNamespace(seller="other", buyer=0, product=0))
        summary = z.summarize(rows)
        self.assertEqual(summary["pairs"]["groups"], 3)
        self.assertEqual(summary["pairs"]["distinctSum"], 39)
        self.assertEqual(summary["sellers"]["distinctSum"], 20)
        self.assertEqual(summary["pairs"]["atLeast"]["19"], 2)
        self.assertEqual(summary["sellers"]["atLeast"]["19"], 1)
        self.assertNotIn("store", str(summary))

    def test_inclusive_boundaries(self):
        groups = {k: range(k) for k in (4, 5, 18, 19, 24, 25, 99, 100)}
        self.assertEqual(
            z.spread(groups)["atLeast"], {"5": 7, "19": 5, "25": 3, "100": 1}
        )

    def test_sealed_research_only_counts(self):
        data = z.verified()
        self.assertEqual(data["pairs"]["groups"], 86135)
        self.assertEqual(data["pairs"]["atLeast"], {"5": 2, "19": 0, "25": 0, "100": 0})
        self.assertEqual(data["sellers"]["groups"], 2885)
        self.assertEqual(
            data["sellers"]["atLeast"], {"5": 1272, "19": 388, "25": 273, "100": 38}
        )
