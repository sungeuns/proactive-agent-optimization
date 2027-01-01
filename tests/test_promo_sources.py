"""Invented examples for a field audit, never redeeming or submitting promotions."""

import json
import unittest

from optional.promo_sources import (
    OUT,
    bodies,
    coverage,
    interval,
    products_for,
    vendor_table,
    windows,
)

EFFECTIVE = "2020-03-01T00:00:00Z/2020-03-08T00:00:00Z"


def sample(**extra):
    return {
        "promotion_id": "DEMO",
        "redemption_channel": "online",
        "product_applicability": "specific_products",
        "offer_type": "generic_code",
        "promotion_effective_dates": EFFECTIVE,
        "generic_redemption_code": "invented",
        **extra,
    }


class PublicSourceTests(unittest.TestCase):
    def test_window_intersection(self):
        self.assertEqual(
            windows(EFFECTIVE.replace("Z", "+0000"), ""), windows(EFFECTIVE, "")
        )
        self.assertIsNone(interval(EFFECTIVE.replace("Z", "+0000")))
        self.assertEqual(windows(EFFECTIVE, ""), (0, 0, 7 * 86400))
        display = "2020-03-05T01:00:00+01:00/2020-03-08T00:00:00-00:01"
        self.assertEqual(windows(EFFECTIVE, display), (4 * 86400, 60, 3 * 86400))
        self.assertIsNone(
            windows(EFFECTIVE, "2020-03-08T00:00:00Z/2020-03-08T10:00:00Z")
        )
        for invalid in (
            "2020-3-01T05:00:00Z",
            "2020-03-01T12:00:00",
            "2020-03-01T12:00:00+03:70",
            "2020-02-30T01:00:00Z",
        ):
            self.assertIsNone(interval(invalid + "/2020-03-08T00:00:00Z"))

    def test_exact_mapping_not_automatic_stacking(self):
        products = [
            {"id": "a", "promotion_id": "DEMO2"},
            {"id": "b", "promotion_id": "XX, DEMO , DEMO"},
            {"id": "c"},
        ]
        self.assertEqual(products_for(sample(), products), {"b"})
        self.assertEqual(
            products_for(sample(product_applicability="all_products"), products),
            {"a", "b", "c"},
        )
        self.assertFalse(products_for(sample(event_applicability="sitewide"), products))
        counts = coverage(
            [sample(long_title="Free shipping over $10, code required")], products
        )
        self.assertEqual(counts["online_candidate"], 1)
        for k in (
            "online_candidate_with_value_type",
            "free_shipping",
            "minimum_purchase_amount",
            "stackable",
            "item_links_with_shipping",
        ):
            self.assertEqual(counts[k], 0)

    def test_missing_code_or_item_link(self):
        products = [{"id": "b", "promotion_id": "DEMO"}]
        self.assertEqual(coverage([sample()], [])["online_candidate"], 0)
        bad = [
            sample(generic_redemption_code=""),
            sample(offer_type="no_code"),
            sample(offer_type="unknown"),
        ]
        self.assertEqual(coverage(bad, products)["online_candidate"], 0)
        self.assertEqual(
            coverage([sample(redemption_channel="in_store")], products)[
                "online_candidate"
            ],
            0,
        )
        self.assertEqual(
            coverage(
                [sample(offer_type="no_code", generic_redemption_code="")], products
            )["online_candidate"],
            1,
        )

    def test_do_not_use_response_as_request(self):
        example = json.dumps({"promotion": {"couponValueType": "PERCENT_OFF"}})
        request = "<pre>POST /promotions:insert\n" + example + "</pre>"
        duplicate = "<pre>GET /promotions:insert\n" + example + "</pre>"
        result = list(bodies(request + duplicate))
        self.assertEqual(len(result), 1)
        self.assertTrue(result[0][0])
        malformed = request.replace("}}", "},}")
        self.assertFalse(next(bodies(malformed))[0])

    def test_ambiguous_extension_table(self):
        page = "<table><tr><td><code>promotion_id</code></td></tr><tr><td><code>generic_redemption_code</code></td></tr></table>"
        self.assertEqual(vendor_table(page, ["promotion_id"])["in_online_example"], 1)
        with self.assertRaises(ValueError):
            vendor_table(page * 2, [])

    def test_published_totals(self):
        data = json.loads(OUT.read_bytes())
        book = data["workbook"]
        self.assertEqual(book["columns"], [9, 12, 17, 24])
        online = book["online"]
        mapped = book["mapped"]
        self.assertEqual(
            online["item_links"],
            mapped["explicit"] + mapped["products"] * online["all_products"],
        )
        self.assertEqual(
            online["item_links_with_shipping"],
            mapped["explicit"]
            - mapped["explicit_without_shipping"]
            + mapped["shipping"] * online["all_products"],
        )
        self.assertEqual(online["resolved_specific"], mapped["distinct_promotions"])
        for name in ("online", "local", "sales"):
            group = book[name]
            self.assertEqual(group["generic"] + group["no_code"], group["rows"])
            self.assertEqual(group["generic_redemption_code"], group["generic"])
            self.assertEqual(
                group["event_rows"] + group["all_products"] + group["specific"],
                group["rows"],
            )
        self.assertEqual(book["sales"]["category_cells"], 6)
        self.assertEqual(data["requests"]["strict_json"], 0)
        self.assertEqual(data["discovery"]["shipping_types"], 3)
        self.assertEqual(data["extension_docs"]["in_online_example"], 7)
