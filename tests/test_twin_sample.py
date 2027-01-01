"""Synthetic rows and anonymous public-template audit only. No original CSVs required."""

import csv
import io
import unittest
from copy import deepcopy
from unittest.mock import patch

from optional import twin_sample as audit

FIRST = {
    "Title": "Synthetic text, with\nline break",
    "URL handle": "synthetic",
    "Published on online store": "TRUE",
    "Status": "Active",
    "SKU": "001",
    "Option1 name": "Size",
    "Option1 value": "A",
    "Product image URL": "",
    "Inventory tracker": "shopify",
    "Inventory quantity": "1",
    "Continue selling when out of stock": "DENY",
    "Price": "5.00",
    "Compare-at price": "8.00",
}
NEXT = FIRST | {
    "Title": "",
    "SKU": "002",
    "Status": "",
    "Published on online store": "",
    "Option1 value": "B",
    "Option1 name": "",
}
IMAGE = {
    "URL handle": "synthetic",
    "Product image URL": "https://example.invalid/never-fetch",
}


def document(*rows):
    out = io.StringIO(newline="")
    writer = csv.DictWriter(out, fieldnames=list(FIRST))
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()


class IndependentReader(unittest.TestCase):
    def test_line_numbers_include_images_but_skip_embedded_line_breaks(self):
        text = document(FIRST, IMAGE, NEXT | {"Price": "0"})
        self.assertEqual(audit.amounts(text), [[1, "5.00"], [3, None]])

    def test_legacy_image_and_untracked_quantity(self):
        text = (
            "Handle,Title,Published,Variant SKU,Variant Inventory Tracker,"
            "Variant Inventory Qty,Variant Inventory Policy,Variant Price,"
            "Variant Compare At Price,Option1 Value,Image Src,Image Alt Text\r\n"
            "example,Demo,true,,,1,deny,5,5,A,,\r\n"
            "example,,,,,,,,,,https://example.invalid/never-fetch,caption\r\n"
        )
        facts = audit.inspect(text)
        self.assertEqual(facts["no_status"], 1)
        self.assertEqual(facts["positive_tracked"], 0)
        self.assertEqual(facts["nonhigher_reference"], 1)
        self.assertEqual(facts["images"], 1)
        self.assertEqual(audit.amounts(text), [[1, "5.00"]])

    def test_multiline_product_blank_titles_and_image_only(self):
        facts = audit.inspect(document(FIRST, NEXT, IMAGE))
        self.assertEqual(
            (facts["records"], facts["multiline"], facts["handles"]), (3, 1, 1)
        )
        self.assertEqual(
            (facts["options"], facts["continuation"], facts["images"]), (2, 1, 1)
        )
        self.assertEqual(facts["active_published"], 2)
        self.assertEqual(facts["sku_unique"], 2)
        self.assertEqual(facts["higher_reference"], 2)
        self.assertNotIn("synthetic", str(facts))

    def test_duplicate_and_untracked_rows(self):
        facts = audit.inspect(
            document(
                FIRST,
                NEXT | {"SKU": "001"},
                NEXT | {"SKU": "", "Inventory tracker": "", "Inventory quantity": "8"},
            )
        )
        self.assertEqual(
            (facts["sku_unique"], facts["sku_duplicate"], facts["sku_blank"]), (0, 2, 1)
        )
        self.assertEqual((facts["untracked"], facts["positive_tracked"]), (1, 2))

    def test_reject_incomplete_variants_image_contamination_and_bad_width(self):
        for bad in (
            document(NEXT),
            document(FIRST, NEXT | {"Price": ""}),
            document(FIRST, IMAGE | {"SKU": "forbidden"}),
            document(FIRST, IMAGE | {"URL handle": "different"}),
            document(FIRST).strip() + ",extra",
            document(FIRST).replace("Price,", "SKU,"),
        ):
            with self.assertRaises(ValueError):
                audit.inspect(bad)

    def test_edits_control_target_rows_only(self):
        inactive = NEXT | {"Inventory tracker": "", "Inventory quantity": ""}
        source = document(FIRST, inactive)
        for name, before, after in audit.pairs(source):
            initial, untouched = csv.DictReader(io.StringIO(before))
            revised, other = csv.DictReader(io.StringIO(after))
            self.assertEqual(untouched, other)
            self.assertEqual(untouched, inactive)
            self.assertEqual(initial["Compare-at price"], "")
            self.assertEqual(revised["Price"], "5.00" if name == "badge" else "4.99")
            self.assertEqual(
                revised["Inventory quantity"], "0" if name == "blocked" else "1"
            )
            self.assertEqual(revised["SKU"], "001")


class Aggregate(unittest.TestCase):
    def test_bundled_counts_without_originals_or_javascript(self):
        with patch.object(audit, "measure", side_effect=AssertionError):
            data = audit.check()
        self.assertEqual(len(data["files"]), 9)
        total = audit.validate(data)
        self.assertEqual(
            (total["records"], total["options"], total["images"]), (7293, 5629, 1664)
        )
        self.assertEqual(
            (total["sku_blank"], total["sku_duplicate"], total["sku_unique"]),
            (713, 89, 4827),
        )
        self.assertEqual(total["higher_reference"], 310)
        self.assertTrue(
            all(entry["self"]["candidates"] == 0 for entry in data["files"].values())
        )
        self.assertEqual(
            {name: trial["candidates"] for name, trial in data["edited"].items()},
            {"drop": 12, "sale": 12, "blocked": 0, "badge": 0},
        )

    def test_reject_extra_fields_fingerprint_and_wrong_counts(self):
        data = audit.check()
        for mutate in (
            lambda f: f["observed"].update(sku="not publishable"),
            lambda f: f.update(sha256="wrong"),
            lambda f: f["self"].update(ignored=1),
            lambda f: f["self"]["counts"].update(sale=True),
            lambda f: f["observed"].update(sku_unique=1),
            lambda f: f["self"].update(candidates=2),
        ):
            test = deepcopy(data)
            mutate(test["files"][audit.CURRENT])
            with self.assertRaises(ValueError):
                audit.validate(test)
