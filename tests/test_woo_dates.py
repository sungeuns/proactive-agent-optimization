"""Check the frozen WooCommerce importer panel without PHP, a store or a database."""

import json
import re
import unittest
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from optional.woo.dates import REPORT, ZONES, shift, summarize, utc


def intended(cell, zone, end):
    """Independent interpretation of the merchant's input cells."""
    if not cell:
        return None
    if cell.isdigit():
        value = datetime.fromtimestamp(int(cell), timezone.utc)
    else:
        expanded = re.sub(r"([+-]\d\d)(\d\d)$", r"\1:\2", cell)
        value = datetime.fromisoformat(expanded.replace("Z", "+00:00"))
        if len(cell) == 10 and end:
            value = value.replace(hour=23, minute=59, second=59)
        if value.tzinfo is None:
            value = value.replace(tzinfo=ZoneInfo(zone))
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class WooDates(unittest.TestCase):
    def setUp(self):
        self.report = json.loads(REPORT.read_bytes())
        self.stores = self.report["stores"]

    def test_reconstruct_expected_times_from_inputs(self):
        self.assertEqual(set(self.stores), set(ZONES))
        self.assertEqual(self.report["wordpress"], "7.2")
        self.assertEqual(self.report["woocommerce"], "11.4.1")
        for zone, store in self.stores.items():
            for name, pair in store["cases"].items():
                for side in ("from", "to"):
                    with self.subTest(zone=zone, name=name, side=side):
                        self.assertEqual(
                            pair["expected_" + side],
                            intended(pair[side], zone, side == "to"),
                        )

    def test_exact_shifts_at_both_boundaries(self):
        preserved = {
            "date_only",
            "local_seconds",
            "offset_seconds",
            "unix_seconds",
            "no_end",
            "z_seconds",
            "zero_seconds",
            "summer_seconds",
        }
        local_shift = {
            "offset_minutes",
            "zero_minutes",
            "z_minutes",
            "half_minutes",
            "compact_minutes",
            "compact_seconds",
            "summer_minutes",
        }
        for zone, store in self.stores.items():
            cases = store["cases"]
            self.assertEqual(set(cases), preserved | local_shift | {"half_seconds"})
            for name, pair in cases.items():
                for side in ("from", "to"):
                    with self.subTest(zone=zone, name=name, side=side):
                        expected = pair["expected_" + side]
                        stored = pair["stored_" + side]
                        if name in preserved:
                            self.assertEqual(stored, expected)
                        elif name in local_shift:
                            local = utc(expected).astimezone(ZoneInfo(zone))
                            self.assertEqual(
                                shift(stored, expected),
                                -local.utcoffset().total_seconds(),
                            )
                        else:
                            self.assertEqual(shift(stored, expected), 1800)

    def test_every_mismatch_preserves_duration(self):
        summary = summarize(self.stores)
        self.assertEqual(summary, self.report["summary"])
        self.assertEqual(
            summary,
            {
                "imports": 80,
                "matching_pairs": 47,
                "unchanged_duration_but_shifted": 33,
            },
        )

    def test_incomplete_or_contradictory_reports_fail(self):
        seoul = self.stores["Asia/Seoul"]
        seoul["cases"]["offset_minutes"]["matches"] = True
        with self.assertRaisesRegex(ValueError, "Inconsistent importer result"):
            summarize(self.stores)
        seoul["cases"].pop("offset_minutes")
        with self.assertRaisesRegex(ValueError, "Incomplete import"):
            summarize(self.stores)
