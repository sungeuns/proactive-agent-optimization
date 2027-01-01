"""Run the variant check offline on small invented groups, without vendor data."""

import json
import unittest
from copy import deepcopy

from optional import variant_transfer as lab

CONTEXT = "https://schema.org"


def variant(sku, stock):
    return {
        "@type": "Product",
        "sku": sku,
        "offers": {
            "@type": "Offer",
            "price": "50.25",
            "priceCurrency": "USD",
            "availability": CONTEXT + "/" + stock,
            "shippingDetails": {"@id": "#ship"},
            "hasMerchantReturnPolicy": {"@id": "#returns"},
        },
    }


def fixture(nested):
    group = {"@context": CONTEXT, "@type": "ProductGroup", "@id": "#bag"}
    block = [group]
    items = [variant("green", "BackOrder"), variant("blue", "InStock")]
    if nested:
        group["hasVariant"] = items
    else:
        items.append({"@type": "Product", "url": "https://example.test/other"})
        for item in items:
            item.update({"@context": CONTEXT, "isVariantOf": {"@id": "#bag"}})
        block.extend(items)
    block.append(
        {
            "@context": CONTEXT,
            "@type": "OfferShippingDetails",
            "@id": "#ship",
            "shippingDestination": {"@type": "DefinedRegion", "addressCountry": "US"},
            "shippingRate": {"@type": "MonetaryAmount", "currency": "USD", "value": "3.25"},
        }
    )
    block.append({"@context": CONTEXT, "@type": "MerchantReturnPolicy", "@id": "#returns"})
    return block


class VariantTransferTests(unittest.TestCase):
    def test_intervention_keeps_original_order_and_links(self):
        for nested in (True, False):
            original = fixture(nested)
            unchanged = deepcopy(original)
            expected = deepcopy(original)
            for i, product in enumerate(lab.variants(expected)):
                product["offers"].update(
                    price=str(680000 + i),
                    priceCurrency="KRW",
                    validThrough="2030-01-01T00:15:00Z",
                )
            expected[-2]["shippingRate"].update(currency="KRW", value="20000")
            expected[-2]["shippingDestination"]["addressCountry"] = "KR"
            self.assertEqual(lab.normalized(original), expected)
            self.assertEqual(original, unchanged)

    def test_nested_and_linked_shapes_and_negative_controls(self):
        result = lab.measure([fixture(True), fixture(False)])
        self.assertEqual(result["inline_shipping_pairs"], 0)
        arms = result["arms"]
        for key in (
            "original",
            "missing_definition",
            "duplicate_first",
            "duplicate_last",
            "wrong_type",
        ):
            self.assertEqual(arms[key]["rejected"], 4)
        self.assertEqual(arms["inline_only"]["unknownTotal"], 4)
        self.assertEqual(arms["inline_only"]["validDisplays"], 0)
        self.assertEqual(arms["no_expiry"]["unreadable"], 4)
        self.assertEqual(arms["normalized"]["priced"], 4)
        self.assertEqual(arms["normalized"]["backorders"], 2)
        self.assertEqual(arms["normalized"]["validDisplays"], 2)
        self.assertEqual(arms["normalized"]["invalidDisplays"], 0)
        self.assertEqual(arms["normalized"]["backorderDisplays"], 0)

    def test_saved_aggregate_retains_all_occurrences(self):
        report = json.loads(lab.REPORT.read_bytes())
        source = json.loads(lab.corpus.REPORT.read_bytes())["sources"][lab.SOURCE]
        self.assertEqual(report["blocks"], source["counts"]["matching_snippets"])
        for row in report["arms"].values():
            self.assertEqual(row["examined"], source["counts"]["direct_offers"])
            fields = ("unknownTotal", "unreadable", "rejected", "priced")
            self.assertEqual(row["examined"], sum(row[k] for k in fields))
        self.assertEqual(report["arms"]["normalized"]["validDisplays"], 4)
        self.assertEqual(report["arms"]["normalized"]["backorderDisplays"], 0)


if __name__ == "__main__":
    unittest.main()
