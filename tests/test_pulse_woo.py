"""Offline evidence checks for a disposable WordPress install, no events emitted."""

import hashlib
import io
import json
import unittest
import zipfile

from optional.pulse_woo import REPORT, grade
from tools import pack_woo


class PrivateWooPulse(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(REPORT.read_bytes())
        self.events = {row["name"]: row for row in self.data["steps"]}

    def test_installed_source_and_archive(self):
        raw = pack_woo.pulse_package()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), self.data["sha256"])
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            self.assertEqual(
                sorted(archive.namelist()),
                [
                    "offerwatch-pulse/offerwatch-pulse.php",
                    "offerwatch-pulse/readme.txt",
                ],
            )

    def test_observed_request_budget_and_visibility(self):
        summary = grade(self.data)
        self.assertEqual(summary["steps"], 73)
        self.assertEqual(summary["renames"], 22)
        self.assertEqual(summary["cart_store_pairs"], 17)
        self.assertEqual(self.events["cart-no-rate"]["reply"]["status"], "no_shipping")
        for name in ("no-stock", "private"):
            self.assertEqual(
                self.events["cart-" + name]["reply"]["status"], "unavailable"
            )
        self.assertIsNone(self.events["store-sku"]["reply"]["total"])
        self.assertEqual(self.events["cart-sku"]["reply"]["total"], 99500)

    def test_same_values_batch_and_private_scope(self):
        for name in (
            "same-product",
            "same-shipping",
            "excluded",
            "same-declaration",
            "production",
        ):
            self.assertEqual(self.events[name]["moves"], 0)
        self.assertEqual(self.events["batch"]["reply"]["saves"], 12)
        self.assertEqual(self.events["batch"]["moves"], 1)
        self.assertTrue(self.data["symlink_ignored"])
        for name in (
            "expired",
            "invalid",
            "too-many",
            "public-root",
            "insecure-mode",
            "deactivate",
        ):
            self.assertIsNone(self.events[name]["pulse"])

    def test_raw_write_is_a_real_missed_change(self):
        before = self.events["store-revert-sku"]
        after = self.events["store-raw"]
        self.assertEqual(before["pulse"], after["pulse"])
        self.assertEqual(
            (before["reply"]["total"], after["reply"]["total"]), (99500, 98000)
        )

    def test_schedule_requires_fresh_quote(self):
        schedule = self.events["schedule"]
        self.assertEqual(schedule["pulse"]["next"], schedule["reply"]["start"])
        self.assertEqual(
            self.events["elapsed-start"]["pulse"]["next"], schedule["reply"]["end"]
        )
        self.assertEqual(self.events["elapsed-end"]["pulse"]["next"], 0)
        self.assertEqual(
            self.events["elapsed-end"]["pulse"], self.events["store-after-end"]["pulse"]
        )
        self.assertEqual(self.events["store-after-end"]["reply"]["total"], 94012)
        self.assertIsNone(self.events["store-scheduled"]["reply"]["total"])

    def test_redact_even_merchant_identifiers_beyond_ids(self):
        self.events["activate"]["pulse"]["sku"] = "EXTRA"
        with self.assertRaises(ValueError):
            grade(self.data)

    def test_repeated_tag_hidden_behind_a_rename_rejected(self):
        self.events["batch"]["pulse"]["tag"] = self.events["activate"]["pulse"]["tag"]
        with self.assertRaises(ValueError):
            grade(self.data)

    def test_intermediate_double_write_rejected(self):
        self.events["batch"]["moves"] = 2
        with self.assertRaises(ValueError):
            grade(self.data)

    def test_forged_amount_or_shipping_rejected(self):
        self.events["cart-shipping"]["reply"]["shipping"] += 1
        with self.assertRaises(ValueError):
            grade(self.data)
