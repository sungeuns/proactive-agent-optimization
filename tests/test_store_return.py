"""Regenerate the merchant comparisons from the saved isolated guest responses."""

import json
import unittest
from copy import deepcopy

from optional.store_return import (
    REPORT,
    ROUTES,
    SKUS,
    STAGES,
    assess,
    markup,
    summarize,
)
from tools.sale_card import compare


class StoreReturn(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(REPORT.read_bytes())
        cls.pieces = cls.data["fragments"]

    def test_regrade(self):
        self.assertEqual(summarize(self.data), self.data["summary"])
        for shop in self.data["stores"].values():
            self.assertEqual(shop["setup"]["theme"], "ipsum")
            self.assertEqual(shop["setup"]["control"]["status"], 403)
            self.assertEqual(shop["orders"], 0)
            self.assertEqual(set(shop["records"]), set(STAGES))
        for role in ("admin", "manager"):
            for channel in ROUTES:
                stats = self.data["summary"][role][channel]
                self.assertEqual(stats["cases"], 35)
                self.assertEqual(stats["same_as_authored"], 35)
                self.assertEqual(stats["matches_current"], 15)
                self.assertEqual(stats["budget_miss"], 10)
                self.assertEqual(stats["budget_false"], 5)

    def test_same_markup_different_merchant_facts(self):
        changes = {
            "initial": [],
            "price": ["price"],
            "end": ["price", "validThrough"],
            "repair": [],
            "deadline": ["validThrough"],
            "raise": ["price", "validThrough"],
            "joint": [],
        }
        for shop in self.data["stores"].values():
            for stage, record in shop["records"].items():
                for sku in SKUS:
                    row = record["products"][sku]
                    self.assertEqual(row["template"], "template-canvas.php")
                    self.assertEqual(row["api_price"], row["cart"])
                    self.assertEqual(row["visible_price"], row["offer_price"])
                    for name, key in row["fields"].items():
                        result = assess(self.pieces[key], sku, stage)
                        self.assertEqual(result["changed"], changes[stage])
                        tagged = sku in ("P-LABELS", "P-BOTH") and name in (
                            "page",
                            "api",
                            "rss2",
                            "atom",
                            "saved",
                        )
                        self.assertEqual(
                            result["readers"], ["labels"] if tagged else []
                        )

    def test_feed_validation_does_not_fix_description(self):
        for shop in self.data["stores"].values():
            for step, record in shop["records"].items():
                for source, feed in record["feeds"].items():
                    self.assertEqual(feed["same_etag_status"], 304)
                    if step != "initial":
                        self.assertEqual(feed["status"], 200)
                    if step in ("price", "end", "deadline", "raise"):
                        sku = "P-BOTH"
                        key = record["products"][sku]["fields"][source]
                        self.assertFalse(
                            compare(markup(sku, step), self.pieces[key])["match"]
                        )

    def test_samples_are_actual_selected_guest_fields(self):
        for step in ("end", "deadline", "raise", "joint"):
            raw = json.loads(REPORT.with_name(f"store-return-{step}.json").read_bytes())
            row = self.data["stores"]["manager"]["records"][step]["products"]["P-BOTH"]
            self.assertEqual(raw, row["sample"])
            self.assertEqual(raw["description"], self.pieces[row["fields"]["api"]])
            self.assertEqual(raw["id"], row["id"])
            self.assertEqual(raw["sku"], "P-BOTH")
            self.assertTrue(raw["on_sale"])
            self.assertEqual(
                raw["prices"],
                {
                    "currency_minor_unit": 0,
                    "currency_code": "KRW",
                    "price": str(row["cart"]),
                    "sale_price": str(row["cart"]),
                },
            )

    def test_detect_incomplete_content_and_role_errors(self):
        for case in ("quote", "role", "missing", "changed"):
            data = deepcopy(self.data)
            record = data["stores"]["manager"]["records"]["price"]
            row = record["products"]["P-PLAIN"]
            if case == "quote":
                row["cart"] += 1
            elif case == "role":
                record["editor"]["identity"]["unfiltered"] = True
            elif case == "missing":
                del row["fields"]["atom"]
            else:
                data["fragments"][row["fields"]["api"]] += "X"
            with self.assertRaises(ValueError):
                summarize(data)
