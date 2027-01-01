"""Verify the existing-SKU patch evidence without a local store."""

import csv
import io
import json
import unittest
from datetime import timedelta

from optional.woo.dates import ZONES, utc
from optional.woo.patch import (
    BASELINE,
    BOUNDED,
    REPORT,
    UNKNOWN,
    check_update,
    projection,
    summarize,
)


class WooPatch(unittest.TestCase):
    def setUp(self):
        self.baseline = json.loads(BASELINE.read_bytes())["stores"]
        self.report = json.loads(REPORT.read_bytes())
        self.stores = self.report["stores"]

    def test_compare_reloaded_dates_to_original_and_current_converter(self):
        self.assertEqual(set(self.stores), set(ZONES))
        for zone, store in self.stores.items():
            original = self.baseline[zone]["cases"]
            rows = list(csv.reader(io.StringIO(projection(zone, original))))
            self.assertEqual(
                rows[0], ["SKU", "Date sale price starts", "Date sale price ends"]
            )
            self.assertEqual(len(rows), 17)
            projected = {sku: [start, end or None] for sku, start, end in rows[1:]}
            for key, row in store["cases"].items():
                with self.subTest(zone=zone, key=key):
                    control = original[key]
                    self.assertEqual(
                        row["before"], [control["stored_from"], control["stored_to"]]
                    )
                    self.assertEqual(
                        row["after"], [control["expected_from"], control["expected_to"]]
                    )
                    self.assertEqual(row["after"], projected["OW-DATE-" + key.upper()])
                    self.assertTrue(row["repeat_unchanged"])

    def test_prices_stock_and_identity(self):
        for zone, store in self.stores.items():
            ids = set()
            for key, row in store["cases"].items():
                with self.subTest(zone=zone, key=key):
                    self.assertEqual(row["changes"], {})
                    terms = row["terms"]
                    self.assertNotIn(terms["id"], ids)
                    ids.add(terms["id"])
                    self.assertEqual(terms["sku"], "OW-DATE-" + key.upper())
                    self.assertEqual(terms["name"], terms["sku"])
                    self.assertEqual(terms["status"], "draft")
                    self.assertEqual(terms["regular_price"], "900000")
                    self.assertEqual(terms["sale_price"], "700000")
                    self.assertEqual(terms["backorders"], "no")
                    qty = {"offset_minutes": 0, "half_seconds": 7}.get(key)
                    self.assertEqual(terms["manage_stock"], qty is not None)
                    self.assertEqual(terms["stock_quantity"], qty)
                    self.assertEqual(
                        terms["stock_status"], "outofstock" if qty == 0 else "instock"
                    )
            for stage in ("first", "repeat"):
                counts = store[stage]
                self.assertEqual(counts["updated"], 16)
                self.assertEqual(sum(counts.values()), 16)

    def test_blank_end_keeps_prior_deadline_and_unknown_sku_is_skipped(self):
        for zone, store in self.stores.items():
            with self.subTest(zone=zone):
                probe = store["blank_end_and_unknown_sku"]
                check_update(probe, {BOUNDED, UNKNOWN}, skipped=1)
                self.assertIsNone(probe["before"][UNKNOWN])
                self.assertIsNone(probe["after"][UNKNOWN])
                before = probe["before"][BOUNDED]
                after = probe["after"][BOUNDED]
                self.assertEqual(before["dates"], store["cases"]["date_only"]["after"])
                self.assertEqual(before["terms"], after["terms"])
                start, end = before["dates"]
                self.assertIsNotNone(end)
                self.assertEqual(
                    utc(after["dates"][0]) - utc(start), timedelta(hours=1)
                )
                self.assertEqual(after["dates"][1], end)

    def test_counts_and_detection_of_changed_evidence(self):
        counts = summarize(self.stores, self.baseline)
        self.assertEqual(counts, self.report["summary"])
        self.assertEqual(
            counts,
            {
                "rows": 80,
                "matched_before": 47,
                "matched_after": 80,
                "repaired": 33,
                "regressions": 0,
                "terms_unchanged": 80,
                "repeat_unchanged": 80,
            },
        )
        self.stores["UTC"]["cases"]["local_seconds"]["after"][0] = None
        self.assertEqual(summarize(self.stores, self.baseline)["regressions"], 1)
        probe = self.stores["UTC"]["blank_end_and_unknown_sku"]
        probe["updated_ids"] = [99_999]
        with self.assertRaisesRegex(ValueError, "Unexpected update"):
            check_update(probe, {BOUNDED, UNKNOWN}, skipped=1)
