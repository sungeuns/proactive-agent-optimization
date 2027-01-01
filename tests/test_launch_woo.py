"""Recheck the saved synthetic Woo, Google mapper, and admin observations."""

import unittest

from optional import launch_woo as study


class LaunchWoo(unittest.TestCase):
    def test_comparison_counts(self):
        result = study.verify(*study.load())
        self.assertEqual(result["plain"], result["pretty"])
        self.assertEqual(
            result["pretty"]["original"],
            {
                "sku": (0, 1, 12),
                "digits": (13, 0, 0),
                "link": (10, 0, 3),
                "both": (13, 0, 0),
                "simple": (5, 0, 8),
                "gtin": (5, 0, 8),
                "observed": (5, 0, 8),
            },
        )
        self.assertEqual(
            result["pretty"]["custom"],
            {
                "sku": (1, 1, 9),
                "digits": (4, 4, 3),
                "link": (4, 4, 3),
                "both": (1, 2, 8),
                "simple": (0, 2, 9),
                "gtin": (0, 1, 10),
                "observed": (3, 0, 8),
            },
        )
        self.assertEqual(result["renamed"]["custom"]["sku"], (0, 1, 10))

    def test_same_request_can_describe_two_source_products(self):
        data, watch, *_ = study.load()
        mapped = data["pretty"]["custom"]["both"]
        original = data["pretty"]["original"]["b"]
        self.assertEqual(mapped["input"], original["input"])
        self.assertNotEqual(mapped["owner"], original["owner"])
        items = data["pretty"]["api"]["include"]["data"]
        self.assertEqual(study.bind("gtin", mapped["input"], items)["id"], 11)
        witness = watch["pretty"]["custom"]["both"]["observed"]
        self.assertIsNone(study.bind("observed", mapped["input"], items, witness))
        self.assertIsNone(
            study.bind("gtin", data["pretty"]["custom"]["gtin_both"]["input"], items)
        )

    def test_custom_offer_alias_requires_current_single_source(self):
        main, supplement, *_ = study.load()
        entry = main["pretty"]["custom"]["opaque"]["input"]
        rows = main["pretty"]["api"]["include"]["data"]
        witness = supplement["pretty"]["custom"]["opaque"]["observed"]
        self.assertEqual(study.bind("observed", entry, rows, witness)["id"], 10)
        for sample in [
            None,
            [],
            witness * 2,
            [witness[0] | {"sku": "LAMP-R"}],
            [witness[0] | {"feedLabel": "US"}],
            [witness[0] | {"id": 11}],
        ]:
            self.assertIsNone(study.bind("observed", entry, rows, sample))
        after = main["renamed"]["api"]["include"]["data"]
        self.assertIsNone(study.bind("observed", entry, after, witness))
        self.assertIsNone(
            study.bind("observed", entry | {"contentLanguage": "ko"}, rows, witness)
        )

    def test_no_position_assumption_or_repeated_identity(self):
        main, seen, pair, audit = study.load()
        pair["admin"].reverse()
        study.verify(main, seen, pair, audit)
        rows = main["pretty"]["api"]["include"]["data"]
        entry = main["pretty"]["original"]["a"]["input"]
        self.assertEqual(study.bind("simple", entry, rows[::-1])["id"], 10)
        base = study.unique(rows, "id", 10)
        for clone in [base, base | {"id": 99}, base | {"id": 99, "permalink": "other"}]:
            self.assertIsNone(study.bind("simple", entry, rows + [clone]))

    def test_damaged_evidence_fails(self):
        for path, value in [
            ((0, "pretty", "api", "variants", "bytes"), 1),
            ((0, "plain", "matches", "small"), 23),
            ((0, "pretty", "catalog", "m", "stored"), "KIT-77"),
            (
                (
                    0,
                    "pretty",
                    "original",
                    "s",
                    "input",
                    "productAttributes",
                    "price",
                    "currencyCode",
                ),
                "USD",
            ),
            ((0, "plain", "custom", "other_id", "input", "offerId"), "gla_10"),
            ((1, "renamed", "original", "a", "observed", 0, "sku"), "LAMP-A"),
            ((2, "admin", 0, "status"), "draft"),
            ((2, "admin", 2, "global_unique_id"), ""),
            ((2, "admin", 1, "date_on_sale_to_gmt"), "2032-01-02T01:02:17"),
            ((2, "admin", 0, "regular_price"), "1"),
            ((2, "products", 0, "productAttributes", "link"), "https://other.invalid/"),
            ((3, "guest"), 200),
        ]:
            with self.subTest(path=path):
                data = study.load()
                node = data
                for key in path[:-1]:
                    node = node[key]
                node[path[-1]] = value
                with self.assertRaises(ValueError):
                    study.verify(*data)
