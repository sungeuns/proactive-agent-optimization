"""The local host rechecks the exact quote independently of either SDK."""

import json
import unittest

from optional.catalog_bridge import REPORT, WITHHELD, project


class CatalogBridgeTest(unittest.TestCase):
    def setUp(self):
        self.data = {
            "sku": "Q",
            "currency": "USD",
            "observed_at": 100,
            "valid_until": 160,
            "version": 2,
            "status": "ready",
            "total": 4298,
        }

    def read(self, now=110, **overrides):
        return project({**self.data, **overrides}, "Q", "USD", now)

    def test_half_open_lifetime(self):
        for now in (100, 159):
            q = self.read(now=now)
            self.assertEqual((q["total"], q["version"], q["stock"]), (4298, 2, True))
            self.assertNotIn("observed_at", q)
        for changes in (
            {"now": 99},
            {"now": 160},
            {"now": True},
            {"now": 100.5},
            {"valid_until": 161},
            {"valid_until": 110},
            {"observed_at": 111},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.read(**changes)

    def test_only_supported_exact_binding(self):
        for changes in (
            {"sku": "K"},
            {"currency": "KRW"},
            {"total": 0},
            {"version": True},
            {"total": 42.98},
            {"total": "4298"},
            {"version": 2**53},
            {"ceiling": 4298},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.read(**changes)
        with self.assertRaises(ValueError):
            project({**self.data, "currency": "EUR"}, "Q", "EUR", 110)
        del self.data["observed_at"]
        with self.assertRaises(ValueError):
            self.read()

    def test_failure_is_never_a_price(self):
        for status in WITHHELD:
            self.assertIsNone(self.read(status=status, total=None))
            with self.assertRaises(ValueError):
                self.read(status=status)
        for status in ("ready", "maybe", None):
            with self.assertRaises(ValueError):
                self.read(status=status, total=None)

    def test_fixed_exercise_counts_match_the_observed_revisions(self):
        report = json.loads(REPORT.read_text(encoding="utf-8"))
        calls = report["calls"]
        self.assertEqual([call[0] for call in calls], [1, 1, 2, 3, 4, 5, 5, 6])
        self.assertEqual(calls[3], [3, "sold_out", None])
        self.assertEqual(calls[5], calls[6])
        self.assertEqual(
            calls[7], [report["receipt_revision"], "ready", report["receipt_cents"]]
        )
        self.assertEqual(report["receipt_cents"], 4298)
        self.assertEqual(report["local_receipts"], 1)
        self.assertEqual(report["revoked_receipts"] + report["withdrawn_receipts"], 0)
        control = report["no_recheck_control"]
        self.assertEqual(control["withdrawn_receipts"], 1)
        self.assertEqual(control["receipt_cents"], calls[4][-1])
        self.assertGreater(calls[5][-1], report["receipt_cents"])
        self.assertEqual(len(report["protocols"]), 2)
