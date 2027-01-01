"""Small invented WDC-shaped lines. No archive, network or third-party libraries."""

import gzip
import json
import unittest
from collections import Counter, defaultdict

from optional import market_sample as sample


def fixture(rows, name="page"):
    terms = {name: term for term, name in sample.TERMS.items()}
    terms["type"] = sample.TYPE
    return b"".join(
        b" ".join(
            (
                sub.encode(),
                terms[key],
                terms.get(obj, obj.encode()),
                f"<https://{name}.invalid/> .\n".encode(),
            )
        )
        for sub, key, obj in rows
    )


PRODUCT = [
    ("_:p", "type", "Product"),
    ("_:p", "offers", "_:o"),
    ("_:o", "type", "Offer"),
    ("_:o", "sku", '"a b"'),
    ("_:o", "availability", '"stock"'),
    ("_:o", "priceSpecification", "_:p1"),
    ("_:p1", "price", '"50"'),
    ("_:p1", "priceCurrency", '"USD"'),
    ("_:p1", "validThrough", '"2030-05-04"'),
    ("_:o", "shippingDetails", "_:d"),
    ("_:d", "shippingDestination", "_:dest"),
    ("_:dest", "addressCountry", '"US"'),
    ("_:d", "shippingRate", "_:rate"),
    ("_:rate", "value", '"0"'),
    ("_:rate", "currency", '"USD"'),
]


def page(rows):
    return sample.page(sample.quads(gzip.compress(fixture(rows))))


class MarketSampleTests(unittest.TestCase):
    def test_duplicate_links_and_most_precise_expiry(self):
        counts = page(
            PRODUCT * 2 + [("_:o", "priceValidUntil", '"2030-05-04T05:00:00+09:00"')]
        )
        self.assertEqual(counts["links"], 1)
        self.assertEqual(counts["price"], 0)
        self.assertEqual(counts["basic_offset"], 1)
        self.assertEqual(counts["basic_date"], 0)
        self.assertEqual(counts["all_offset"], 1)
        self.assertEqual(page(PRODUCT)["basic_date"], 1)
        self.assertEqual(page(PRODUCT)["currency_USD"], 1)
        self.assertEqual(sample.precision(b'"2030-02-30"'), 0)
        self.assertEqual(sample.precision(b'"20300101"'), 0)
        self.assertEqual(sample.precision(b'"2030-02-28 12:20:10"'), 2)

    def test_dont_join_unrelated_shipping_or_prices(self):
        for value, expected in [('"false"', 1), ('"true"', 0), ('"unknown"', 0)]:
            result = page(PRODUCT + [("_:d", "doesNotShip", value)])
            self.assertEqual(result["delivery"], expected)
        split = PRODUCT.copy()
        split[12] = ("_:other", "shippingRate", "_:rate")
        split.append(("_:o", "shippingDetails", "_:other"))
        self.assertEqual(page(split)["basic_shipping_details"], 1)
        self.assertEqual(page(split)["delivery"], 0)
        split[7] = ("_:o", "priceCurrency", '"USD"')
        self.assertEqual(page(split)["basic"], 0)

    def test_boundary_truncation_and_page_scope(self):
        hosts = defaultdict(Counter)
        data = (
            fixture(PRODUCT, "first")
            + fixture(PRODUCT[:5], "second")
            + fixture(PRODUCT[5:], "third")
            + fixture(PRODUCT, "last")
            + b"partial"
        )
        counts = sample.partition(gzip.compress(data), hosts, set())
        self.assertEqual(counts["pages"], 2)
        self.assertEqual(counts["links"], 1)
        self.assertEqual(counts["basic"], 0)
        repeated = gzip.compress(data[:-7] + fixture(PRODUCT, "second"))
        with self.assertRaises(ValueError):
            sample.partition(repeated, hosts, set())

    def test_archived_sums_and_units(self):
        report = json.loads(sample.REPORT.read_bytes())
        self.assertEqual([p["part"] for p in report["shards"]], list(sample.PARTS))
        totals = report["counts"]
        for key, value in totals.items():
            self.assertEqual(sum(p["counts"][key] for p in report["shards"]), value)
        self.assertEqual(totals["links"], 128576)
        self.assertEqual(
            sum(c["links"] for c in report["basic_date_currency"].values()),
            totals["basic_date"],
        )
        self.assertEqual(report["hosts_with_any"]["links"], 512)
        for counts in (totals, report["without_largest"]):
            self.assertEqual(
                counts["basic_expiry"],
                sum(
                    counts["basic_" + k]
                    for k in ("date", "local", "offset", "unparsed")
                ),
            )
            self.assertEqual(counts["all_fields"], 1)
            self.assertEqual(counts["all_offset"], 0)
            self.assertLessEqual(
                counts["all_fields"], counts["basic_expiry_shipping_details"]
            )
        self.assertEqual(
            totals["links"] - report["largest_host_links"],
            report["without_largest"]["links"],
        )


if __name__ == "__main__":
    unittest.main()
