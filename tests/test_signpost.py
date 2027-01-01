"""Recheck ordinary HTML, UCP and local selection against the seeded products."""

import json
import unittest
from collections import Counter
from copy import deepcopy

from optional import signpost as lab
from optional import signpost_html as html


class Discovery(unittest.TestCase):
    def test_status(self):
        shops = lab.load()
        self.assertEqual(
            lab.totals(shops),
            {
                "items": 200,
                "immediate": 151,
                "pending": 27,
                "unit_changes": 74,
                "flag_changes": 99,
            },
        )
        for s in shops["shops"]:
            self.assertEqual(s["native"]["first"], s["native"]["duplicate"])
            self.assertEqual(s["native"]["outside"][1], 1)
            self.assertNotIn("token", json.dumps(s))
            for i, changed in enumerate(s["changed"]):
                self.assertEqual(changed[3], int(i % 4 < 2))
                self.assertEqual(changed[1], f"OW-{i}")

    def test_mutations(self):
        original = lab.load()
        for path, key, value in [
            (["native", "over"], 0, 200),
            (["native"], "availability_difference", []),
            (["rows", 0], 1, "WRONG"),
            (["changed", 0], 2, 0),
            (["sizes", "item"], 0, 1),
            ([], "orders", 1),
        ]:
            data = deepcopy(original)
            row = data["shops"][0]
            for k in path:
                row = row[k]
            row[key] = value
            with self.assertRaises(ValueError):
                lab.check(data)

    def test_head_only(self):
        tag = '<link data-offerwatch="v1" data-prices="a&amp;b">'
        h = lab.Head("<html><head>" + tag + "</head><body>" + tag + "</body></html>")
        self.assertEqual(h.hints, [{"data-offerwatch": "v1", "data-prices": "a&b"}])
        self.assertEqual(h.sizes, [len(tag)])
        with self.assertRaises(ValueError):
            lab.Head('<head><link data-offerwatch="v1" data-offerwatch="v1"></head>')

    def test_ordinary_page(self):
        data = html.load()
        counts = Counter(r[1] for s in data["shops"] for r in s["before"])
        self.assertEqual(counts, {"BackOrder": 27, "InStock": 151, "OutOfStock": 22})
        totals = html.totals(data)
        self.assertEqual(totals["native"], [76844, 2454])
        self.assertEqual(totals["compact"], [4416, 1238])
        self.assertLess(totals["native"][1], 2 * totals["compact"][1])
        data["shops"][0]["before"][2][1] = "InStock"
        with self.assertRaises(ValueError):
            html.check(data)

    def test_ambiguous_or_missing_offer(self):
        offer = {
            "@type": "Offer",
            "priceSpecification": [{"priceCurrency": "KRW", "price": "90000"}],
            "availability": "https://schema.org/BackOrder",
            "url": "local",
        }
        product = {"@type": "Product", "sku": "A", "url": "local", "offers": [offer]}

        def parse(records):
            content = (
                '<script type="application/ld+json">'
                + json.dumps({"@graph": records})
                + "</script>"
            )
            return html.Product(content).offer("local", "A")

        self.assertEqual(parse([product]), (90000, "BackOrder", []))
        for records in (
            [],
            [product, product],
            [product | {"sku": "B"}],
            [product | {"offers": []}],
            [product | {"url": "elsewhere"}],
        ):
            with self.assertRaises(ValueError):
                parse(records)
        offer["priceSpecification"].append({"priceCurrency": "KRW", "price": "100000"})
        with self.assertRaises(ValueError):
            parse([product])

    def test_plugin_manifest(self):
        import io
        import zipfile

        data = lab.signpost_plugin.package()
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            self.assertEqual(tuple(z.namelist()), lab.signpost_plugin.FILES)
            self.assertIsNone(z.testzip())
