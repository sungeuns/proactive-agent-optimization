"""Exercise the SQLite inbox using minimal one-item cart observations."""

import json
import unittest

from optional.woo.compare import REPORT
from optional.woo.gate import amount, replay


def quote(total):
    return {"status": "ready", "total": total, "currency": "KRW", "count": 1}


class WooGate(unittest.TestCase):
    def setUp(self):
        self.controls = {
            "before_change": quote(100_000),
            "fee_change": quote(100_001),
            "stock_change": {
                "status": "unavailable",
                "total": None,
                "currency": "KRW",
                "count": 0,
            },
        }

    def test_blind_control_and_last_check(self):
        result = replay(self.controls)
        self.assertEqual(result["initial"], 150_000)
        self.assertEqual(result["ceiling"], 100_000)
        self.assertEqual(result["currency"], "KRW")
        cached, checked = result["cached"], result["rechecked"]
        self.assertEqual((cached["inbox"], cached["stale"]), (3, 2))
        self.assertEqual((checked["inbox"], checked["stale"]), (1, 0))
        for policy in (cached, checked):
            self.assertEqual(
                policy["cases"]["positive"],
                {"decision": "recorded", "inbox": 1, "total": 100_000},
            )
            self.assertEqual(
                policy["cases"]["revoked"],
                {"decision": "inactive", "inbox": 0, "total": None},
            )
        for name, decision in (
            ("fee_change", "ineligible"),
            ("stock_change", "withheld"),
        ):
            self.assertEqual(cached["cases"][name]["total"], 100_000)
            self.assertEqual(
                checked["cases"][name],
                {"decision": decision, "inbox": 0, "total": None},
            )

    def test_frozen_guest_controls_reproduce_inbox_results(self):
        report = json.loads(REPORT.read_bytes())
        for route in ("cart", "rest"):
            with self.subTest(route=route):
                self.assertEqual(replay(report["controls"][route]), report["gate"])
        self.assertEqual(report["gate"], replay(self.controls))

    def test_recheck_can_record_a_different_qualifying_amount(self):
        self.controls["fee_change"] = quote(99_999)
        result = replay(self.controls)
        self.assertEqual(result["cached"]["stale"], 2)
        self.assertEqual(result["rechecked"]["stale"], 0)
        self.assertEqual(result["rechecked"]["inbox"], 2)
        self.assertEqual(result["rechecked"]["cases"]["fee_change"]["total"], 99_999)

    def test_explicit_unavailability_with_a_leftover_price(self):
        self.controls["stock_change"] = dict(quote(100_000), stock=False)
        case = replay(self.controls)["rechecked"]["cases"]["stock_change"]
        self.assertEqual(case, {"decision": "withheld", "inbox": 0, "total": None})

    def test_no_usable_initial_candidate(self):
        self.controls["before_change"] = {"status": "unavailable"}
        self.controls["fee_change"] = quote(99_999)
        result = replay(self.controls)
        for policy in ("cached", "rechecked"):
            self.assertEqual(result[policy]["inbox"], 0)

    def test_only_ready_matching_one_unit_quotes_are_usable(self):
        for field, value in (
            ("status", "unavailable"),
            ("sku", "DIFFERENT"),
            ("eligible", False),
            ("currency", "JPY"),
            ("decimals", 2),
            ("count", True),
            ("count", 2),
            ("total", None),
            ("total", True),
            ("total", 0),
            ("total", "100000"),
        ):
            with self.subTest(field=field, value=value):
                self.assertIsNone(amount(quote(100_000) | {field: value}))
