"""Offline examples for the narrow documentation reader and saved report."""

import json
import unittest
from unittest.mock import Mock

from optional import offer_corpus as corpus


class CorpusTests(unittest.TestCase):
    def test_source_formats_ignore_page_metadata_and_partial_properties(self):
        path = Mock(suffix=".html")
        path.read_text.return_value = (
            '<script type="application/ld+json">0</script>'
            '<pre>&lt;script type="application/ld+json"&gt;<span>[]</span>&lt;/script&gt;</pre>'
            '<pre>"offers": {}</pre><pre>{"@context":"test"}</pre>'
        )
        self.assertEqual(list(corpus.examples(path)), ["[]", '{"@context":"test"}'])
        path.suffix = ".txt"
        path.read_text.return_value = (
            'TYPES: X\nJSON:\n<script type="application/ld+json">{}</script>'
        )
        self.assertEqual(list(corpus.examples(path)), ["{}"])

    def test_direct_offer_only_and_unambiguous_local_shipping(self):
        terms = {
            "@id": "#delivery",
            "@type": "OfferShippingDetails",
            "shippingDestination": {"addressCountry": "KR"},
            "shippingRate": {"currency": "KRW", "value": 0},
        }
        offer = {
            "@type": "Offer",
            "price": 700,
            "priceCurrency": "KRW",
            "shippingDetails": {"@id": "#delivery"},
            "priceValidUntil": "2030-01-02",
        }
        product = {"@type": "Product", "sku": "Q", "offers": [offer, {"@type": "AggregateOffer"}]}
        data = corpus.summarize(
            [
                json.dumps([product, terms]),
                json.dumps([product, terms, terms]),
                json.dumps(product),
                json.dumps(offer),
                "{...}",
            ]
        )
        counts = data["counts"]
        self.assertEqual(data["distinct_skus"], 1)
        self.assertEqual(counts["direct_offers"], 3)
        self.assertEqual(counts["all_four"], 1)
        self.assertEqual(counts["all_four_with_offset"], 0)
        self.assertEqual(counts["non_json"], 1)

    def test_rate_needs_matching_region_and_active_price_currency(self):
        price = {"price": 50, "priceCurrency": "USD", "validThrough": "2030-01-02T10:00:00Z"}
        offer = {
            "priceSpecification": [{"priceType": "StrikethroughPrice", "price": 60}, price],
            "shippingDetails": [
                {"shippingRate": {"value": 1, "currency": "USD"}},
                {
                    "shippingDestination": {"addressCountry": "US"},
                    "shippingRate": {"value": 1, "currency": "EUR"},
                },
            ],
        }
        row = corpus.fields({}, offer, {})
        self.assertTrue(row["expiry_with_offset"])
        self.assertTrue(row["currency"])
        self.assertTrue(row["shipping_destination"])
        self.assertFalse(row["shipping_rate"])

    def test_public_totals(self):
        report = json.loads(corpus.REPORT.read_bytes())
        self.assertEqual(report["schema_commit"], corpus.SCHEMA_COMMIT)
        self.assertEqual(set(report["sources"]), set(corpus.FILES))
        totals = report["counts"]
        for key, value in totals.items():
            self.assertEqual(value, sum(s["counts"][key] for s in report["sources"].values()))
        self.assertEqual(totals["direct_offers"], 19)
        self.assertEqual(totals["all_four"], 1)
        self.assertEqual(totals["all_four_with_offset"], 0)
        for key in corpus.FIELDS:
            self.assertEqual(report["missing"][key] + totals[key], 19)


if __name__ == "__main__":
    unittest.main()
