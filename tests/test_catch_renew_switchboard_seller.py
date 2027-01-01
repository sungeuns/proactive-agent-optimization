"""Offline regression checks against both local WooCommerce stores."""

import json
from unittest import TestCase

from optional import catch_renew_switchboard_seller as seller


class SwitchboardSeller(TestCase):
    def setUp(self):
        self.runs = json.loads(seller.RAW.read_bytes())
        self.data = self.runs[0]

    def event(self, name):
        return next(e for e in self.data["events"] if e["name"] == name)

    def test_paired_result(self):
        report = seller.check()
        self.assertEqual(report["runs"], 2)
        row = report["perRun"]
        self.assertEqual(row["wooSaves"], 335)
        self.assertEqual(row["wooSaveRequests"], row["ticks"])
        self.assertEqual(row["bulletinChanges"], 20)
        self.assertEqual(row["missedBySwitchboard"], [])
        self.assertEqual(
            row["missedBySaveOnly"], ["shipping", "password", "unlock", "delete"]
        )
        self.assertEqual(row["extraTicks"], ["quantity"])
        self.assertEqual(row["batches"], [["bulk", 64, 1], ["clear", 63, 1]])

    def test_counterexamples(self):
        for name, field, value in [
            ("outside", "moves", 1),
            ("schedule", "next", None),
            ("launch", "private", 1),
            ("extend", "digest", self.event("launch")["digest"]),
            ("quantity", "changed", False),
            ("direct", "moves", 0),
            ("shipping", "saves", 1),
            ("bulk", "moves", 64),
            ("bulk", "rows", 63),
            ("cancel", "bytes", 0),
            ("clear", "status", 500),
            ("recovery", "changed", False),
        ]:
            with self.subTest(name=name, field=field):
                event = self.event(name)
                original = event[field]
                event[field] = value
                with self.assertRaises(ValueError):
                    seller.derive(self.data)
                event[field] = original

    def test_guard_failures(self):
        for row in self.data["guards"]:
            with self.subTest(guard=row[0]):
                row[2] = 1
                with self.assertRaises(ValueError):
                    seller.derive(self.data)
                row[2] = 0

    def test_sale_not_saved(self):
        self.data["guards"][-1][3] -= 1
        with self.assertRaises(ValueError):
            seller.derive(self.data)

    def test_new_inputs_require_new_measurement(self):
        self.data["inputs"].pop("tools/offerwatch_renew_switchboard_woo.php")
        with self.assertRaises(ValueError):
            seller.derive(self.data)

    def test_repeat_required(self):
        with self.assertRaises(ValueError):
            seller.repeat([self.data, self.data])
        self.runs[1]["events"].pop()
        with self.assertRaises(ValueError):
            seller.repeat(self.runs)

    def test_no_payload_or_private_details(self):
        self.event("bulk")["token"] = "extra"
        with self.assertRaises(ValueError):
            seller.derive(self.data)
