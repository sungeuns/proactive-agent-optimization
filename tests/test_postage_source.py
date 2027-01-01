import json
from unittest import TestCase

from optional import postage_source as audit


class PostageSourceTest(TestCase):
    def setUp(self):
        self.area = {"@type": "DefinedRegion", "addressCountry": "KR"}
        self.fee = {"@type": "MonetaryAmount", "currency": "KRW", "value": "0"}
        self.detail = {
            "@type": "OfferShippingDetails",
            "shippingDestination": self.area,
            "shippingRate": self.fee,
        }

    def test_country_and_explicit_zero(self):
        result = audit.rate(self.detail, "KRW")
        self.assertEqual(
            (result["single"], result["zero"], result["kr_krw"]), (1, 1, 1)
        )
        self.assertIsNone(audit.rate(self.detail, "EUR"))
        for invalid in (None, "", -1, "0.01", "0,000", True, ["0"]):
            self.fee["value"] = invalid
            self.assertIsNone(audit.rate(self.detail, "KRW"))
        self.fee["value"] = 2500
        self.assertEqual(audit.rate(self.detail, "KRW")["zero"], 0)

    def test_ambiguous_shipping(self):
        for extra in (
            {"shippingRate": [self.fee, self.fee]},
            {"shippingDestination": self.area | {"postalCode": "x"}},
            {"doesNotShip": True},
            {"shippingSettingsLink": "x"},
            {"shippingRate": self.fee | {"minValue": 0}},
        ):
            self.assertIsNone(audit.rate(self.detail | extra, "KRW"))
        self.assertIsNone(audit.one([1, 1]))
        self.assertEqual(audit.literal(b'"PLN"@pl'), "PLN")
        self.assertIsNone(audit.literal(b'"PLN"@pl:bad'))

    def test_header_names(self):
        self.assertFalse(
            any(
                audit.headers(
                    ["Variant Requires Shipping", "shipping_weight", "shipping details"]
                ).values()
            )
        )
        self.assertEqual(
            audit.headers(
                ["shipping(country:price)", "free shipping threshold", "Shipping_Label"]
            ),
            dict.fromkeys(audit.FIELDS, 1),
        )

    def test_anonymous_evidence(self):
        data = audit.verify(json.loads(audit.read(audit.OUT, audit.PIN)))
        wc = data["wdc"]["counts"]
        self.assertEqual(
            [
                wc[k]
                for k in (
                    "links",
                    "details",
                    "single",
                    "pl_pln",
                    "basic_single",
                    "kr_krw",
                )
            ],
            [128576, 265, 6, 6, 1, 0],
        )
        self.assertEqual(data["wdc"]["hosts"]["single"], 1)
        self.assertEqual(data["teaching"]["via_reference"], 6)
        self.assertEqual(data["shopify"]["options"], 5629)
        self.assertEqual(data["merchant"]["seller_files_in_sample"], 0)

        def counts_only(obj):
            if isinstance(obj, dict):
                for v in obj.values():
                    counts_only(v)
            else:
                self.assertIs(type(obj), int)

        counts_only(data)
        wc["single"] = 100
        with self.assertRaises(ValueError):
            audit.verify(data)
