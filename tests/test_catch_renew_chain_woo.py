"""Mutation and paired-evidence tests for WooCommerce lab snapshots."""

import json
import unittest
from copy import deepcopy

from optional import catch_renew_chain_woo as lab


class ChainStore(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = lab.verified()

    def test_matches_controls(self):
        summary = lab.check(self.data)
        self.assertEqual(summary["checks"], 34)
        self.assertEqual(
            summary["serial"]["remembered"],
            {
                "attempts": 8,
                "same": 3,
                "over": 2,
                "different": 3,
                "held": 2,
            },
        )
        self.assertEqual(
            summary["serial"]["current"],
            {
                "attempts": 7,
                "same": 3,
                "over": 3,
                "different": 2,
                "held": 2,
            },
        )
        self.assertEqual(summary["batches_ms"], [340, 326, 372])

    def test_four_answers_from_same_listing(self):
        zero = self.data["rows"][0]["listing"]
        rows = [
            row
            for row in self.data["rows"]
            if all(
                row["listing"][k] == zero[k]
                for k in ("html", "offer", "zone", "shipping")
            )
        ]
        self.assertEqual(len(rows), 6)
        self.assertEqual(
            [r["cart"]["total"] for r in rows], [100000, 100001, 0, 0, 100000, 101000]
        )
        exact = zero["html"].encode()
        ld = json.dumps(
            zero["offer"], separators=(",", ":"), ensure_ascii=False
        ).encode()
        self.assertEqual((len(exact), len(ld)), (632, 1378))

    def test_fees_not_in_raw_markup(self):
        a, b = (self.data["rows"][i]["listing"] for i in (0, 6))
        self.assertEqual((a["html"], a["offer"]), (b["html"], b["offer"]))
        self.assertNotEqual(a["shipping"], b["shipping"])
        self.assertEqual(lab.page_price(a["html"]), 96000)
        self.assertEqual(
            lab.page_price(self.data["rows"][8]["listing"]["html"]), 120000
        )

    def test_markup_and_structured_disagreement(self):
        original = self.data["rows"][0]["listing"]
        for before, after in (
            ("96,000", "96,001"),
            ("&#8361;", "$"),
            ("1 in stock", "2 in stock"),
            ("Mug", "Cup"),
        ):
            with self.subTest(before=before), self.assertRaises(ValueError):
                lab.validate_listing(
                    {**original, "html": original["html"].replace(before, after)},
                    96000,
                    4000,
                )
        for key, value in (
            ("price", "96001"),
            ("priceCurrency", "USD"),
            ("availability", "https://schema.org/OutOfStock"),
        ):
            x = deepcopy(original)
            x["offer"]["offers"][0][key] = value
            with self.subTest(field=key), self.assertRaises(ValueError):
                lab.validate_listing(x, 96000, 4000)

    def test_cart_integrity(self):
        for field, new in (
            ("zone", "04524"),
            ("status", 201),
            ("total", 100000),
            ("available", True),
            ("quantity", True),
            ("at", 0),
        ):
            doc = deepcopy(self.data)
            doc["rows"][4]["cart"][field] = new
            with self.subTest(field=field), self.assertRaises(ValueError):
                lab.check(doc)

    def test_isolated_changes_and_fanout(self):
        for tag in ("time", "interleave", "batch", "wrong", "order"):
            doc = deepcopy(self.data)
            match tag:
                case "time":
                    doc["rows"][0]["requested"] = 0
                case "interleave":
                    doc["rows"][2]["change"] = None
                case "batch":
                    doc["batches"][1]["carts"].pop()
                case "wrong":
                    doc["batches"][1]["carts"][0]["status"] = 201
                case "order":
                    doc["batches"].reverse()
            with self.subTest(tag=tag), self.assertRaises(ValueError):
                lab.check(doc)
