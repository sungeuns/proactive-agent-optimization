"""Compare the original WooCommerce product ID to Google's default offer ID."""

import copy
import csv
import io
import json
import unittest

from tools import offerwatch_renew_connect as src
from tools import offerwatch_renew_connect_pair as pair
from tools import offerwatch_renew_connect_woo as woo

HEAD = [
    "ID",
    "Type",
    "SKU",
    "Published",
    "Visibility in catalog",
    "Date sale price starts",
    "Date sale price ends",
    "Tax status",
    "In stock?",
    "Backorders allowed?",
    "Sale price",
    "Regular price",
    "Shipping class",
    "Name",
]


def csv_bytes(rows):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(HEAD)
    writer.writerows(rows)
    return stream.getvalue().encode("utf-8-sig")


def micros(n):
    return {"currencyCode": "KRW", "amountMicros": str(n * 1_000_000)}


def payload(rows):
    return json.dumps(rows).encode()


class PairTests(unittest.TestCase):
    def setUp(self):
        self.products = [
            [
                "10",
                "simple, virtual",
                "OW-A",
                "1",
                "visible",
                "2032-11-07 5:12:03",
                "2032-11-07 5:12:08",
                "none",
                "1",
                "0",
                "90000.00",
                "120000",
                "",
                "One, two\nthree",
            ],
            [
                "11",
                "simple",
                "own.11",
                "1",
                "visible",
                "",
                "",
                "none",
                "0",
                "0",
                "",
                "135000",
                "",
                "",
            ],
        ]
        self.listings = [
            {
                "offerId": "gla_10",
                "contentLanguage": "en",
                "feedLabel": "KR",
                "productAttributes": {
                    "price": micros(120000),
                    "salePrice": micros(90000),
                    "salePriceEffectiveDate": {
                        "startTime": "2032-11-07T05:12:03+09:00",
                        "endTime": "2032-11-07T05:12:08+09:00",
                    },
                    "availability": "IN_STOCK",
                    "shipping": [{"country": "KR", "price": micros(0)}],
                },
            },
            {
                "offerId": "gla_11",
                "contentLanguage": "en",
                "feedLabel": "KR",
                "productAttributes": {
                    "price": micros(135000),
                    "availability": "OUT_OF_STOCK",
                    "shipping": [{"country": "KR", "price": micros(2300)}],
                },
            },
        ]

    def convert(self, products=None, listings=None):
        return pair.convert(
            csv_bytes(self.products if products is None else products),
            payload(self.listings if listings is None else listings),
            2300,
        )

    def test_skus_order_and_regular_only_cancellation(self):
        output = self.convert(listings=self.listings[::-1])
        self.assertEqual(output, woo.convert(csv_bytes(self.products), 2300))
        feed = src.feed(output)
        self.assertEqual(list(feed), ["OW-A", "own.11"])
        self.assertEqual(
            feed["own.11"], (135000, None, None, None, "out_of_stock", 2300)
        )
        self.assertEqual(feed["OW-A"][-1], 0)
        self.assertEqual(feed["OW-A"][3] - feed["OW-A"][2], 5)

    def test_same_instant_across_midnight(self):
        attrs = self.listings[0]["productAttributes"]
        attrs["salePriceEffectiveDate"] = {
            "startTime": "2032-11-06T20:12:03Z",
            "endTime": "2032-11-06T20:12:08Z",
        }
        self.assertIn(b"2032-11-07T05:12:03+09:00", self.convert())

    def test_one_or_both_endpoints_absent(self):
        for keys in ((5,), (6,), (5, 6)):
            products = copy.deepcopy(self.products)
            for k in keys:
                products[0][k] = ""
            with self.subTest(keys=keys), self.assertRaises(ValueError):
                self.convert(products=products)
        del self.listings[0]["productAttributes"]["salePriceEffectiveDate"]
        with self.assertRaises(ValueError):
            self.convert()
        self.products[0][5:7] = ["", ""]
        with self.assertRaises(ValueError):
            self.convert()

    def test_wrong_second_or_utc_offset(self):
        for attr, stamp in [
            ("startTime", "2032-11-07T05:12:04+09:00"),
            ("endTime", "2032-11-07T05:12:09+09:00"),
            ("endTime", "2032-11-07T05:12:08Z"),
            ("startTime", "2032-11-07T05:12:03"),
            ("startTime", "2032-11-07T05:12:03.5+09:00"),
        ]:
            listings = copy.deepcopy(self.listings)
            listings[0]["productAttributes"]["salePriceEffectiveDate"][attr] = stamp
            with self.subTest(stamp=stamp), self.assertRaises(ValueError):
                self.convert(listings=listings)

    def test_missing_extra_duplicate_and_custom_ids(self):
        a, b = self.listings
        for listings in (
            [a],
            [a, b, {**b, "offerId": "gla_12"}],
            [a, a],
            [b, {**b, "offerId": "GLA_11"}],
            *[
                [{**a, "offerId": k}, b]
                for k in ("OW-A", "10", "gla_010", "GLA_10", "gla_99")
            ],
            [{**a, "offerId": "gla_11"}, {**b, "offerId": "gla_10"}],
        ):
            with (
                self.subTest(keys=[r["offerId"] for r in listings]),
                self.assertRaises(ValueError),
            ):
                self.convert(listings=listings)
        for column, value in [(0, "10"), (0, "011"), (2, "ow-a")]:
            rows = copy.deepcopy(self.products)
            rows[1][column] = value
            with (
                self.subTest(column=column, value=value),
                self.assertRaises(ValueError),
            ):
                self.convert(products=rows)

    def test_price_stock_shipping_and_cancelled_sale(self):
        for index, key, value in [
            (0, "price", micros(119999)),
            (0, "salePrice", micros(89999)),
            (0, "availability", "OUT_OF_STOCK"),
            (1, "availability", "IN_STOCK"),
            (0, "shipping", [{"country": "KR", "price": micros(2300)}]),
            (1, "shipping", [{"country": "KR", "price": micros(0)}]),
            (1, "salePrice", micros(110000)),
        ]:
            listings = copy.deepcopy(self.listings)
            listings[index]["productAttributes"][key] = value
            with self.subTest(index=index, key=key), self.assertRaises(ValueError):
                self.convert(listings=listings)

    def test_only_bounded_json_arrays(self):
        raw = csv_bytes(self.products)
        masquerading = (
            woo.convert(raw, 2300)
            .replace(b"OW-A", b"gla_10")
            .replace(b"own.11", b"gla_11")
        )
        for invalid in [
            None,
            b"",
            masquerading,
            b"\xff",
            b"[]",
            b"[" * 2500 + b"]" * 2500,
            payload(self.listings).replace(
                b'"gla_10"', b'"gla_20", "offerId":"gla_10"'
            ),
        ]:
            with self.subTest(value=str(invalid)[:40]), self.assertRaises(ValueError):
                pair.convert(raw, invalid, 2300)
