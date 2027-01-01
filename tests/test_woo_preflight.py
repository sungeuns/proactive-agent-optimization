"""Check the WordPress staging ZIP and its recorded comparisons without a database."""

import hashlib
import io
import json
import unittest
import zipfile
from collections import Counter
from datetime import datetime
from pathlib import Path

from optional.woo.dates import REPORT as BASELINE
from optional.woo.dates import ZONES, shift, utc
from optional.woo.preflight import REPORT, Table, additional, invalid_cases, summary
from tools.pack_woo import package


class Preflight(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(REPORT.read_bytes())
        cls.stores = cls.data["stores"]

    def test_current_sources_equal_activated_staging_zip(self):
        data = package()
        self.assertEqual(self.data["plugin_sha256"], hashlib.sha256(data).hexdigest())
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = ["offerwatch/offerwatch.php", "offerwatch/readme.txt"]
            self.assertEqual(archive.namelist(), names)
            self.assertIsNone(archive.testzip())
            for name in names:
                source = Path(__file__).resolve().parents[1] / "woocommerce" / name
                self.assertEqual(archive.read(name), source.read_bytes())
                self.assertEqual(archive.getinfo(name).external_attr >> 16, 0o100644)
            self.assertIn(b"Version: 0.1.0", archive.read(names[0]))

    def test_raw_import_panel_reproduces_frozen_controls(self):
        original = json.loads(BASELINE.read_bytes())["stores"]
        self.assertEqual(set(self.stores), set(ZONES))
        self.assertEqual(self.data["wordpress"], "7.2")
        self.assertEqual(self.data["woocommerce"], "11.4.1")
        for zone, result in self.stores.items():
            previous = original[zone]["cases"]
            raw = result["before_shift_seconds"]
            self.assertEqual(set(raw), (set(previous) - {"no_end"}) | set(additional()))
            for key, item in previous.items():
                if key != "no_end":
                    self.assertEqual(
                        raw[key],
                        [
                            shift(item["stored_" + side], item["expected_" + side])
                            for side in ("from", "to")
                        ],
                    )

    def test_expanded_panel_has_independent_reference_instants(self):
        fixtures = additional()
        self.assertEqual(len(fixtures), 85)
        for a, b, start, end in fixtures.values():
            self.assertEqual(datetime.fromisoformat(a), utc(start))
            self.assertEqual(datetime.fromisoformat(b), utc(end))
            self.assertLess(datetime.fromisoformat(a), datetime.fromisoformat(b))
        for row in self.stores.values():
            self.assertEqual(row["matched_after_external_import"], 100)
            self.assertEqual(row["catalog_snapshots_equal"], 2)

    def test_second_panel_permissions_and_limits(self):
        for result in self.stores.values():
            self.assertEqual(result["invalid_inputs"], sorted(invalid_cases()))
            for flag in ("denied_role", "denied_nonce", "denied_product", "fresh_get"):
                self.assertIs(result[flag], True)
            rows = result["control_states"]
            self.assertEqual(len(rows), 10)
            for key in ("OW-FREE", "OW-GOOD"):
                self.assertEqual(rows[key], ["match", []])
            self.assertEqual(rows["OW-DRIFT"], ["match", ["current"]])
            self.assertEqual(rows["OW-NOSALE"], ["match", ["sale"]])
            self.assertEqual(rows["OW-BACKORDER"], ["match", ["backorders"]])
            self.assertEqual(rows["OW-OPEN"], ["different", []])
            for key in ("OW-DUP", "OW-VARIABLE", "OW-MISSING", "ow-date-date_only"):
                self.assertEqual(rows[key], ["unavailable", []])

    def test_recompute_miss_categories(self):
        self.assertEqual(self.data["summary"], summary(self.stores))
        counts = Counter()
        for store in self.stores.values():
            for a, b in store["before_shift_seconds"].values():
                if a == b:
                    counts["same_shift" if a else "equal"] += 1
                else:
                    counts[
                        "start_only"
                        if not b
                        else "end_only"
                        if not a
                        else "both_distinct"
                    ] += 1
        self.assertEqual(dict(counts), self.data["summary"]["before"])
        self.assertTrue(
            all(
                counts[k]
                for k in (
                    "start_only",
                    "end_only",
                    "both_distinct",
                    "same_shift",
                    "equal",
                )
            )
        )
        self.assertEqual(sum(counts.values()), 500)

    def test_rendered_duplicates_cannot_hide_missing_products(self):
        row = '<tr data-state="match" data-flags="stock"><th>A</th><td>Match</td><td>first</td><td>last</td><td>Stock</td></tr>'
        with self.assertRaisesRegex(ValueError, "Malformed results"):
            Table().feed(row + row)
