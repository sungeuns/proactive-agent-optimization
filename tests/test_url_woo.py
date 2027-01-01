"""Verify URL identity using captured synthetic pages and actual REST response rows."""

import json
import unittest
from copy import deepcopy

from optional.url_woo import (
    FIELDS,
    REPORT,
    SINGLE,
    grade,
    grade_single,
    include_from_links,
    malformed,
    matches,
    slug_from_url,
)

STYLES = ("plain", "normal", "category")


class URLWoo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(REPORT.read_bytes())

    def test_one_supplied_url_fresh_install(self):
        data = json.loads(SINGLE.read_bytes())
        self.assertEqual(grade_single(data), {"matched": 10, "ready": 9, "controls": 6})
        case = data["single"]["page"]
        self.assertEqual(len(case["wp"]["rows"]), 1)
        self.assertNotEqual(case["wp"]["rows"][0]["link"], case["page"]["url"])
        self.assertNotIn("woo", case)
        numeric = data["single"]["numeric_id"]
        self.assertTrue(numeric["page"]["url"].endswith("/10/"))
        self.assertEqual(numeric["woo"]["rows"][0]["id"], 17)

    def test_replay(self):
        result = grade(self.data)
        for style in STYLES:
            with self.subTest(style=style):
                arm = result[style]
                self.assertEqual(arm["pages"], 8 if style == "category" else 10)
                self.assertEqual(arm["ready"], arm["pages"] - 1)
                self.assertEqual(arm["jsonld_exact"], arm["pages"] - 2)
                self.assertEqual(arm["related_wrong"], arm["pages"] - 1)
                self.assertEqual(
                    (arm["woo"], arm["direct"], arm["direct_wrong"]), (8, 8, 1)
                )

    def test_hangul_single_hit_points_at_another_product(self):
        for style in STYLES:
            d = self.data[style]
            api = d["api"]
            rows = d["index"]["rows"]
            self.assertEqual(api["mixed"]["slug"], "lamp-한글42")
            self.assertEqual(api["mixed"]["rows"], [])
            self.assertIn("%25ed", api["mixed_encoded"]["uri"])
            self.assertEqual(api["mixed_encoded"]["slug"], "lamp-42")
            (wrong,) = api["mixed_encoded"]["rows"]
            self.assertEqual(wrong["id"], rows["ascii"]["id"])
            self.assertNotEqual(wrong["permalink"], rows["mixed"]["url"])
            self.assertIsNone(
                matches(d["pages"]["mixed"], api["wp"], api["mixed_encoded"])
            )
            self.assertEqual(api["korean_encoded"]["slug"], "")
            for key in ("korean_encoded", "zero"):
                self.assertEqual(api[key]["headers"]["X-WP-Total"], 111)
                self.assertEqual(len(api[key]["rows"]), 10)
            for key in ("korean", "mixed"):
                self.assertEqual(api["direct_" + key]["rows"][0]["id"], rows[key]["id"])
                self.assertEqual(
                    matches(d["pages"][key], api["wp"], api["include"])["id"],
                    rows[key]["id"],
                )

    def test_numeric_and_duplicate_slugs(self):
        for style in STYLES:
            arm = self.data[style]
            rows = arm["index"]["rows"]
            self.assertEqual(rows["collision"]["slug"], "lamp-42-2")
            self.assertEqual(rows["zero"]["slug"], "lab-lamp-zero")
            self.assertEqual(
                slug_from_url(rows["numeric_id"]["url"]), str(rows["ascii"]["id"])
            )
            self.assertEqual(
                arm["api"]["direct_numeric_id"]["rows"][0]["id"], rows["ascii"]["id"]
            )
            self.assertEqual(arm["api"]["direct_digits"]["status"], 404)
            for key in ("digits", "numeric_id"):
                p = arm["pages"][key]
                if style == "category":
                    self.assertEqual(p["status"], 404)
                    self.assertEqual(
                        p["query"],
                        "product_cat=home&product=lighting&page=" + rows[key]["slug"],
                    )
                else:
                    self.assertEqual(p["id"], rows[key]["id"])

    def test_omitted_and_zero_sku(self):
        for style in STYLES:
            d = self.data[style]
            wp = d["api"]["wp"]
            woo = d["api"]["include"]
            for key, sku in (("blank", ""), ("digit_sku", "0")):
                page = d["pages"][key]
                self.assertEqual(page["jsonld"][0]["sku"], page["id"])
                (rec,) = [row for row in woo["rows"] if row["id"] == page["id"]]
                self.assertEqual(rec["sku"], sku)
                self.assertEqual(matches(page, wp, woo), rec if sku else None)

    def test_reject_unrelated_pages_and_mismatched_evidence(self):
        for style in STYLES:
            arm = self.data[style]
            wp = arm["api"]["wp"]
            store = arm["api"]["include"]
            for key in malformed(arm["index"], style):
                self.assertIsNone(matches(arm["pages"][key], wp, store))
            for signal in (
                "shortlink",
                "postid",
                "button",
                "alternate",
                "canonical",
                "https://api.w.org/",
            ):
                page = deepcopy(arm["pages"]["mixed"])
                page["head"][signal] = (
                    arm["pages"]["ascii"]["head"][signal]
                    if signal != "https://api.w.org/"
                    else ["https://example.invalid/"]
                )
                self.assertIsNone(matches(page, wp, store))
            ambiguous = wp["rows"] + [wp["rows"][0]]
            with self.assertRaises(ValueError):
                include_from_links(arm["index"]["rows"].values(), ambiguous)
            self.assertEqual(arm["pages"]["wrong"]["status"], 301)
            self.assertFalse(arm["pages"]["page"]["product"])

    def test_projected_responses_and_limits(self):
        batch = self.data["bulk"]
        calls = batch["api"]
        for key in ("woo100", "include", "asc"):
            call = calls[key]
            self.assertEqual(
                set(call["common"]) | set(call["rows"][0]), set(FIELDS.split(","))
            )
            self.assertEqual(len(call["rows"]), 100)
        self.assertEqual(len(calls["page2"]["rows"]), 1)
        self.assertEqual(calls["default"]["headers"]["X-WP-TotalPages"], 10)
        self.assertEqual(calls["wp101"]["status"], 400)
        self.assertEqual(calls["woo101"]["status"], 400)
        for errors in grade(self.data)["wrong_if_zipped"].values():
            self.assertGreater(errors, 0)
        # Reordering WP response rows cannot change the URL-to-ID association.
        self.assertEqual(
            include_from_links(batch["input"][:100], calls["wp100"]["rows"]),
            include_from_links(batch["input"][:100], calls["wp100"]["rows"][::-1]),
        )

    def test_same_permalink_can_name_a_new_product(self):
        old = self.data["category"]
        new = self.data["reuse"]
        self.assertEqual(new["page"]["url"], old["pages"]["ascii"]["url"])
        self.assertNotEqual(new["page"]["id"], old["pages"]["ascii"]["id"])
        self.assertIsNone(matches(new["page"], old["api"]["wp"], new["woo"]))
        self.assertIsNone(matches(new["page"], old["api"]["wp"], old["api"]["include"]))
