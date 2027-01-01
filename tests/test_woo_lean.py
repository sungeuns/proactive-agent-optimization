"""Replay the exact WooCommerce response bytes, projections and local decisions."""

import gzip
import hashlib
import unittest
import zlib

from optional.woo import batch, lean
from tools import woo_watch

# Hash the three original WP bodies in order. Compression sizes use independent
# gzip members, level 6, mtime zero, zlib 1.3.2.
PINNED = {
    "48": (
        "d80724f44a77f77e3e3e35268b8abe3715fa34e3e8dcf26787ff0fe2e6ac4523",
        [38420, 38623, 15448],
        [1226, 1197, 680],
    ),
    "160": (
        "91145add0ff0ba84d80b533f676f165ede4c5ae5d48d7c98e77d33a5b3ac9de1",
        [38466, 38670, 15467],
        [1231, 1229, 677],
    ),
    "array_control": (
        "e5684eca7e0ae3953d7eed18cd78bcea45e846d008de5265cf6382855cac26c1",
        [19699, 19904, 7960],
        [947, 929, 494],
    ),
}


class StoreProjection(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = woo_watch.load(lean.REPORT)
        cls.stores = cls.report["stores"]

    def test_wp_response_bytes_per_page(self):
        self.assertEqual(set(self.stores), {"48", "160"})
        self.assertEqual(self.report["versions"]["wordpress"], "7.2")
        self.assertEqual(self.report["versions"]["woocommerce"], "11.4.1")
        self.assertEqual(self.report["gzip_level"], 6)
        self.assertEqual(self.report["ceiling_krw"], 80000)
        for count, store in self.stores.items():
            self.assertEqual(store["orders"], 0)
            for mode in ("full", "lean", "array_control"):
                key = mode if mode == "array_control" else count
                digest, lengths, zipped = PINNED[key]
                item = store[mode]
                self.assertEqual(list(map(len, item["pages"])), [100, 100, 40])
                raw = [lean.body(page) for page in item["pages"]]
                self.assertEqual(hashlib.sha256(b"".join(raw)).hexdigest(), digest)
                self.assertEqual(list(map(len, raw)), lengths)
                self.assertEqual(item["page_bytes"], lengths)
                self.assertEqual(item["body_bytes"], sum(lengths))
                self.assertEqual(item["page_gzip_bytes"], zipped)
                self.assertEqual(item["gzip_bytes"], sum(zipped))
                self.assertEqual(
                    item["page_hashes"], [hashlib.sha256(b).hexdigest() for b in raw]
                )
                packed = [gzip.compress(b, compresslevel=6, mtime=0) for b in raw]
                self.assertEqual([gzip.decompress(b) for b in packed], raw)
                if zlib.ZLIB_RUNTIME_VERSION == "1.3.2":
                    self.assertEqual(list(map(len, packed)), zipped)

    def test_nested_projection_and_array_control(self):
        dotted = (
            "id,sku,type,prices.price,prices.currency_code,prices.currency_minor_unit,"
            "prices.price_range,is_purchasable,is_in_stock,is_on_backorder"
        )
        projected = {"currency_code", "currency_minor_unit", "price", "price_range"}
        for count, store in self.stores.items():
            full, leaner, control = (
                store[k] for k in ("full", "lean", "array_control")
            )
            self.assertEqual(full["fields"], woo_watch.FIELDS)
            self.assertEqual(leaner["fields"], dotted)
            self.assertEqual(control["fields"], dotted)
            self.assertEqual(leaner, full | {"fields": dotted})
            self.assertEqual(full["price_objects_before_filter"], 240)
            self.assertEqual(control["price_objects_before_filter"], 240)
            self.assertEqual(len(full["returned_price_fields"]), 11)
            self.assertEqual(set(control["returned_price_fields"]), projected)
            products, _ = batch.panel(int(count))
            for page, reduced in zip(full["pages"], control["pages"], strict=True):
                for row, small in zip(page, reduced, strict=True):
                    self.assertEqual(set(row), set(woo_watch.FIELDS.split(",")))
                    self.assertEqual(
                        sorted(row["prices"]), full["returned_price_fields"]
                    )
                    self.assertEqual(
                        small,
                        row | {"prices": {k: row["prices"][k] for k in projected}},
                    )
                    i = int(row["sku"].removeprefix("OW-"))
                    current, sale, stock = products[i]
                    self.assertEqual(row["type"], "simple")
                    self.assertEqual(row["prices"]["price"], str(current))
                    self.assertEqual(
                        row["prices"]["regular_price"],
                        "100000" if sale else str(current),
                    )
                    self.assertEqual(row["is_in_stock"], stock != "outofstock")
                    self.assertEqual(row["is_on_backorder"], stock == "onbackorder")

    def test_api_pages_match_planned_reads_and_buyer_decisions(self):
        for count, store in self.stores.items():
            products, _ = batch.panel(int(count))
            ids = [row["id"] for page in store["full"]["pages"] for row in page]
            self.assertEqual(ids, sorted(set(ids)))
            rows = lean.watches(ids)
            expected = {
                k: [] for k in ("confirm_cart", "unknown", "above", "unavailable")
            }
            for pid, (price, _, stock) in zip(ids, products, strict=True):
                choice = (
                    "unavailable"
                    if stock != "instock"
                    else "above"
                    if price > 80000
                    else "confirm_cart"
                )
                expected[choice].append(pid)
            self.assertEqual(len(expected["confirm_cart"]), 89)
            for mode in lean.MODES:
                item = store[mode]
                for path, page in zip(woo_watch.plan(rows), item["pages"], strict=True):
                    self.assertEqual(
                        path, woo_watch.PREFIX + ",".join(str(r["id"]) for r in page)
                    )
                self.assertEqual(woo_watch.shortlist(rows, item["pages"]), expected)
                self.assertEqual(
                    item["shortlist"], {k: len(v) for k, v in expected.items()}
                )

    def test_invalid_source_or_contents_rejected(self):
        datum = self.stores["48"]["lean"]
        records = [row for page in datum["pages"] for row in page]
        ids = [row["id"] for row in records]
        products, _ = batch.panel(48)
        fixture = datum | {
            "ids": ids,
            "records": records,
            "page_rows": [100, 100, 40],
            "price_objects": 240,
        }
        observed = lean.capture("lean", fixture, products)
        self.assertEqual(observed["pages"], datum["pages"])
        for mutation in (
            {"ids": ids[::-1]},
            {"fields": woo_watch.FIELDS},
            {"page_hashes": datum["page_hashes"][::-1]},
            {"page_rows": [100, 99, 41]},
            {"body_bytes": 0},
            {"records": [records[0] | {"type": "variable"}, *records[1:]]},
        ):
            with self.assertRaises(ValueError):
                lean.capture("lean", fixture | mutation, products)
