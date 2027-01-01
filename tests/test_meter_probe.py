"""Compare the WP-CLI archive with the independently known SKU prices."""

import json
import unittest
from copy import deepcopy
from hashlib import sha256

from optional import meter_probe as probe


class MeterProbe(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw = probe.OUT.read_bytes()
        if sha256(raw).hexdigest() != probe.PIN:
            raise AssertionError("Expected the recorded CLI sample")
        cls.data = json.loads(raw)
        cls.steps = cls.data["steps"]

    def test_all_guest_charges_and_disclosures(self):
        prices = [98000, 97000, 96000, 99000]
        for step in self.steps:
            fee, minimum = step["policy"]
            self.assertTrue(step["productsMatch"])
            self.assertEqual(step["writes"], [])
            for i, price in enumerate(prices):
                receipt = step["receipts"][i]
                self.assertEqual(receipt["sku"], f"A{i}")
                self.assertEqual(receipt["total"] - receipt["shipping"], price)
                self.assertEqual(receipt["shipping"], 0 if minimum <= price else fee)
            self.assertEqual(step["receipts"][4]["status"], "unavailable")
        self.assertEqual(self.data["orders"], 0)
        self.assertEqual(
            probe.verify(self.data),
            {
                "snapshots": 7,
                "ready": 28,
                "noFee": 13,
                "unavailable": 7,
                "rejected": 22,
            },
        )

    def test_inclusive_threshold_and_reversal(self):
        series = [r["receipts"][1]["total"] for r in self.steps]
        self.assertEqual(series, [103000, 100000, 97000, 100000, 97000, 97000, 103000])
        self.assertEqual(self.steps[0], self.steps[-1])
        self.assertEqual([s["policy"][1] for s in self.steps[2:4]], [97000, 97001])

    def test_rejection_controls_present(self):
        bad = self.data["rejected"]
        self.assertEqual(len(bad), len(set(bad)))
        for reason in (
            "virtual",
            "hidden",
            "backorder",
            "variant",
            "child",
            "fraction",
            "rateTax",
            "coupon",
            "regional",
            "password",
            "duplicate",
            "wrongOrder",
            "classCost",
        ):
            self.assertIn(reason, bad)
        self.assertEqual(len(bad), 22)

    def test_no_mutated_receipt_or_coverage_is_accepted(self):
        for key, new in [
            ("shipping", 0),
            ("sku", "A3"),
            ("total", 104001),
            ("count", 2),
            ("tax", 1),
            ("coupon_applied", True),
        ]:
            copy = deepcopy(self.data)
            copy["steps"][0]["receipts"][0][key] = new
            with self.assertRaises(ValueError):
                probe.verify(copy)
        for key, new in [
            ("policy", [0, 100000]),
            ("productsMatch", False),
            ("writes", ["UPDATE"]),
        ]:
            copy = deepcopy(self.data)
            copy["steps"][0][key] = new
            with self.assertRaises(ValueError):
                probe.verify(copy)

    def test_local_exporter_contains_no_store_mutation_calls(self):
        php = probe.SCRIPT.read_text()
        self.assertIn("PHP_SAPI !== 'cli'", php)
        self.assertIn("new WP_REST_Request('GET'", php)
        for call in (
            "update_option(",
            "delete_option(",
            "->save(",
            "wp_insert_post(",
            "wp_update_post(",
            "->add_to_cart(",
        ):
            self.assertNotIn(call, php)
