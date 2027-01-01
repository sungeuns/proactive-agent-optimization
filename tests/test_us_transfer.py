"""USD replay tests use invented source snippets and checked-in aggregate counts."""

import json
import unittest
from decimal import Decimal
from unittest.mock import patch

from optional import us_transfer as lab


def snippet():
    return """
    [
      {"@context":"https://schema.org", "@type":"ProductGroup", "hasVariant":[
        {"@type":"Product","sku":"mint","offers":{
          "@type":"Offer","price":12.29,"priceCurrency":"USD",
          "availability":"https://schema.org/InStock","shippingDetails":{"@id":"#ship"}
        }},
        {"@type":"Product","sku":"plum","offers":{
          "@type":"Offer","price":"14.98","priceCurrency":"USD",
          "availability":"https://schema.org/BackOrder","shippingDetails":{"@id":"#ship"}
        }}
      ]},
      {"@context":"https://schema.org","@type":"OfferShippingDetails","@id":"#ship",
        "shippingRate":{"@type":"MonetaryAmount","currency":"USD","value":2.71},
        "shippingDestination":{"@type":"DefinedRegion","addressCountry":"US"}}
    ]
    """


class USDTransferTests(unittest.TestCase):
    def test_independent_cents_and_stock(self):
        block = json.loads(snippet(), parse_float=Decimal)
        self.assertEqual(
            lab.targets(block),
            [
                {"sku": "mint", "price": 1229, "fee": 271, "stock": True},
                {"sku": "plum", "price": 1498, "fee": 271, "stock": False},
            ],
        )
        for value in ("1.00000000000000001", Decimal("0.005"), -1):
            with self.assertRaises(ValueError):
                lab.cents(value)
        with self.assertRaises(ValueError):
            lab.measure([snippet().replace("12.29", "12.2900000000000001")])

    def test_controls_require_budget_margin_and_no_prior_end(self):
        for raw in (
            snippet().replace("12.29", "57.29"),
            snippet().replace('"US"', '"CA"'),
            snippet().replace('"USD"', '"EUR"'),
            snippet().replace(
                '"price":12.29', '"price":12.29,"validThrough":"2030-01-01T00:01Z"'
            ),
            snippet().replace('"@id":"#ship"', '"@id":"#absent"', 1),
        ):
            with self.assertRaises(ValueError):
                lab.measure([raw])

    def test_raw_examples_and_repeated_occurrences(self):
        result = lab.measure([snippet(), "[...]", snippet()])
        self.assertEqual(result["snippets"], 3)
        self.assertEqual(result["non_json"], 1)
        self.assertEqual(result["distinct_skus"], 2)
        self.assertEqual(result["offers"], 4)
        self.assertNotIn("mint", json.dumps(result))
        self.assert_scores(result, 2, 2)

    def test_source_drift_stops_before_scoring(self):
        with (
            patch.object(lab.corpus, "examples", return_value=[snippet()]),
            self.assertRaisesRegex(ValueError, "digest"),
        ):
            lab.source_texts()

    def test_aggregate_agrees_with_source_audit(self):
        report = json.loads(lab.REPORT.read_bytes())
        source = json.loads(lab.corpus.REPORT.read_bytes())["sources"][lab.SOURCE]
        self.assertEqual(report["snippet_sha256"], source["snippet_sha256"])
        self.assertEqual(report["distinct_skus"], source["distinct_skus"])
        self.assertEqual(report["offers"], source["counts"]["direct_offers"])
        self.assertEqual(report["non_json"], source["counts"]["non_json"])
        self.assertTrue(report["synthetic_checkout"])
        self.assert_scores(report, 4, 2)

    def assert_scores(self, result, ready, backorders):
        n = ready + backorders
        self.assertEqual(
            result["read"],
            {
                "missing_end": n,
                "unreadable": n,
                "matched_with_end": n,
                "backorders": backorders,
            },
        )
        for key, delay, extra in (
            ("matching", 15, 0),
            ("higher_checkout", 15, 1),
            ("last_second", 899, 0),
            ("exclusive_end", 900, 0),
        ):
            score = result["trials"][key]
            self.assertEqual(
                (score["delay_s"], score["extra_checkout_cents"]), (delay, extra)
            )
            self.assertEqual(score["backorder_displays"], 0)
            self.assertEqual(
                score["before"],
                {"hit": 0, "miss": ready, "invalid": 0, "quiet": backorders},
            )
            good = ready if not extra and delay < 900 else 0
            wrong = ready if extra else 0
            self.assertEqual(
                score["after"],
                {
                    "hit": good,
                    "miss": ready - good,
                    "invalid": wrong,
                    "quiet": backorders,
                },
            )
            self.assertEqual(score["gained"], good)
            self.assertEqual(score["invalid_created"], wrong)
            self.assertEqual(score["expired_in_queue"], ready if delay == 900 else 0)


if __name__ == "__main__":
    unittest.main()
