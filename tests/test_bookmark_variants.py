"""Independent checks of the seven offline Woo option projections."""

import json
import unittest
from copy import deepcopy
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from optional import bookmark_variants as lab


class BookmarkVariants(unittest.TestCase):
    def setUp(self):
        with patch.object(lab, "shop", side_effect=AssertionError):
            self.data = lab.load()
        self.cases = self.data["cases"]
        self.ids = self.data["ids"]

    def test_explicit_type_and_pairing(self):
        for row in self.cases.values():
            self.assertEqual(row["plain"], [])
            children = {c["id"]: c for c in row["children"]}
            self.assertEqual(set(children), {11, 12, 13})
            self.assertEqual(row["direct"], children[12])
            for item in row["parent"]["variations"]:
                c = children[item["id"]]
                self.assertEqual(c["attributes"], [])
                self.assertEqual(c["parent"], row["parent"]["id"])
                url = urlsplit(c["permalink"])
                self.assertEqual(url.netloc, "offerwatch.invalid")
                self.assertEqual(
                    parse_qs(url.query)["attribute_size"],
                    [item["attributes"][0]["value"]],
                )

    def test_minimum_vs_exact_total(self):
        observed = {}
        for key in ("base", "shipping", "eligible"):
            r = self.cases[key]
            self.assertEqual(r["parent"]["prices"]["price"], "80000")
            unit = int(r["direct"]["prices"]["price"])
            observed[key] = (unit, r["cart"]["total"])
            self.assertEqual(unit + r["cart"]["shipping"], r["cart"]["total"])
        self.assertEqual(
            observed,
            {
                "base": (120000, 120000),
                "shipping": (90000, 105000),
                "eligible": (85000, 100000),
            },
        )

    def test_empty_even_when_purchasable(self):
        row = self.cases["empty"]
        self.assertIs(row["direct"]["is_purchasable"], True)
        self.assertIs(row["direct"]["is_in_stock"], False)
        self.assertEqual(row["cart"]["status"], "unavailable")
        self.assertEqual(
            self.cases["base"]["wrongParent"]["status"], "invalid_variation"
        )

    def test_reassigned_attribute_even_when_quote_matches(self):
        changed = self.cases["changed"]
        self.assertEqual(changed["cart"], self.cases["eligible"]["cart"])
        self.assertEqual(changed["form"], {"selected": "queen", "ids": [11]})
        self.assertEqual(changed["linkCart"]["total"], 95000)
        self.assertEqual(changed["linkCart"]["sku"], "BED-SINGLE")
        self.assertFalse(lab.accepts(changed, self.ids))

    def test_moved_sku(self):
        row = self.cases["moved"]
        self.assertEqual(row["form"]["ids"], [12])
        self.assertEqual(row["bySku"][0]["id"], 11)
        self.assertEqual(row["skuCart"]["sku"], "BED-QUEEN")
        self.assertEqual(row["skuCart"]["total"], 95000)
        self.assertFalse(lab.accepts(row, self.ids))

    def test_quote_and_duplicate_controls(self):
        good = self.cases["pretty"]
        self.assertEqual(
            [k for k, r in self.cases.items() if lab.accepts(r, self.ids)],
            ["eligible", "pretty"],
        )
        for field, value in [
            ("total", 99999),
            ("shipping", 0),
            ("count", 2),
            ("sku", "BED-SINGLE"),
            ("currency", "USD"),
        ]:
            r = deepcopy(good)
            r["cart"][field] = value
            self.assertFalse(lab.accepts(r, self.ids))
        good["parent"]["variations"].append(
            {"id": 14, "attributes": [{"name": "size", "value": "queen"}]}
        )
        self.assertFalse(lab.accepts(good, self.ids))

    def test_no_order_or_personal_data(self):
        self.assertEqual(self.data["orders"], 0)
        self.assertNotRegex(
            json.dumps(self.data).lower(),
            r"postcode|04524|cookie|nonce|@|cart-token|cart_key|session|address",
        )
        self.cases["empty"]["cart"]["total"] = 0
        with self.assertRaises(ValueError):
            lab.check(self.data)


if __name__ == "__main__":
    unittest.main()
