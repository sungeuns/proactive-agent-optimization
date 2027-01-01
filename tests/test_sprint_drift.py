"""Offline replay of the isolated Woo cart captures. No network or PHP needed."""

import json
import unittest

from optional import sprint_drift as drift


class DriftTest(unittest.TestCase):
    def setUp(self):
        self.report = json.loads(drift.REPORT.read_bytes())
        self.data = self.report["capture"]
        self.rows = self.data["changes"]["rows"]
        self.guarded = self.data["with_plugin"]["rows"]

    def test_replay_and_denominators(self):
        summary = drift.grade(self.data)
        self.assertEqual(summary, self.report["summary"])
        changes = summary["changes"]
        self.assertEqual(
            [
                changes[key]
                for key in (
                    "steps",
                    "comparable",
                    "different",
                    "false_low",
                    "missed_low",
                )
            ],
            [25, 24, 10, 3, 2],
        )
        self.assertEqual(
            (changes["get"]["requests"], changes["fresh"]["requests"]), (25, 75)
        )
        self.assertLess(changes["get"]["body_bytes"], changes["fresh"]["body_bytes"])

    def test_admin_and_option_changes_leave_cached_shipping(self):
        changes = {
            "minimum",
            "raise_minimum",
            "dearer",
            "cheaper",
            "option-up",
            "option-down",
            "option-free",
            "option-paid",
        }
        self.assertEqual(sum(r["step"] == "invalidate" for r in self.rows), 8)
        for r in self.rows:
            with self.subTest(step=r["step"]):
                self.assertEqual(r["changed"], r["step"] == "invalidate")
                if r["step"] in changes:
                    self.assertNotEqual(r["get"]["values"][1], r["fresh"]["values"][1])
                    self.assertEqual(r["get"]["requests"][0]["rates"], 0)
                    self.assertEqual(r["fresh"]["requests"][2]["rates"], 1)
                if r["step"] == "invalidate":
                    self.assertEqual(r["get"]["requests"][0]["rates"], 1)
                    self.assertEqual(r["get"]["values"], r["fresh"]["values"])

    def test_packing_is_current_but_shipping_still_stale(self):
        fees = [r for r in self.rows if r["step"] == "fee-on"]
        self.assertEqual(
            [r["get"]["values"] for r in fees], [[97500, 2500, 2200, 102200]] * 2
        )
        self.assertEqual([r["fresh"]["values"][-1] for r in fees], [102200, 103700])

    def test_stock_error_preserves_old_display(self):
        r = next(r for r in self.guarded if r["step"] == "out")
        self.assertEqual(
            (r["http"]["code"], r["get"]["display"], r["get"]["errors"]),
            (200, 100000, 1),
        )
        self.assertFalse(r["http"]["echo"])
        self.assertIsNone(r["fixed"])
        self.assertEqual(r["fresh"]["requests"][-1]["code"], 400)

    def test_agreement_during_midflight_price_change(self):
        self.assertEqual(len(self.data["races"]), 3)
        for row in self.data["races"]:
            self.assertEqual(
                [
                    row[k]["values"][-1]
                    for k in ("high", "public", "get", "fresh", "same_address", "reset")
                ],
                [102200, 100000, 100000, 101500, 100000, 101500],
            )
            self.assertEqual(row["age_ms"], sorted(row["age_ms"]))

    def test_idle_and_repeated_reads_cross_policy_boundary(self):
        run = self.data["aging"]
        self.assertFalse(run["shipping_version_changed"])
        for r in run["readings"]:
            for key in ("idle", "active"):
                self.assertEqual(r[key]["values"][-1], 100000)
                self.assertEqual(r[key + "_ms"] < 120000, r["target_s"] < 120)
            self.assertEqual(r["fresh"]["values"][-1], 101500)
        self.assertEqual(run["after"]["values"][-1], 101500)

    def test_plugin_absent_duplicate_request_and_previous_response(self):
        before = self.data["without_plugin"]
        self.assertFalse(any(r["http"].get("echo") for r in before["rows"]))
        repeated = [r for r in self.guarded if r["kind"] == "repeat"]
        self.assertEqual(len(repeated), 3)
        self.assertTrue(
            all(not r["http"]["echo"] and not r["http"]["rates"] for r in repeated)
        )
        self.assertEqual(repeated[1]["get"]["values"][-1], 100000)
        self.assertEqual(repeated[1]["fresh"]["values"][-1], 101500)
        self.assertEqual(self.guarded[4]["get"]["values"][-1], 101500)
        test = self.data["with_plugin"]["echo_test"]
        self.assertTrue(all(r["origin_echo"] for r in test))
        self.assertEqual(
            [r["old_echo_substituted"] for r in test], [False, True, False]
        )
        self.assertEqual([r["accepted"] for r in test], [True, False, True])
        self.assertFalse(before["echo_test"][0]["accepted"])

    def test_echo_does_not_override_shipping_or_address_policy(self):
        for r in self.guarded:
            if r["kind"] == "fresh":
                self.assertEqual(r["http"]["echo"], r["step"] != "out")
                self.assertEqual(r["get"]["values"], r["fresh"]["values"])
                self.assertEqual(
                    r["fixed"] is not None,
                    bool(r["get"]["values"] and r["get"]["values"][1] == 2500),
                )
        controls = self.data["with_plugin"]["changed_address"]
        self.assertEqual([r["case"] for r in controls], ["billing", "email", "street"])
        for r in controls:
            self.assertTrue(r["http"]["echo"])
            self.assertIsNotNone(r["general"])
            self.assertIsNone(r["fixed"])
        for key in ("postcode", "quantity", "other"):
            self.assertIsNone(self.data["address"][key]["values"])

    def test_tampered_echo_or_incomplete_capture_fails(self):
        self.guarded[4]["http"]["rates"] = 0
        with self.assertRaises(ValueError):
            drift.grade(self.data)
        self.guarded[4]["http"]["rates"] = 1
        self.rows.pop()
        with self.assertRaises(ValueError):
            drift.grade(self.data)

    def test_no_credentials_or_contact_values_in_report(self):
        self.assertNotRegex(
            drift.REPORT.read_text(),
            r"(?i)[a-f0-9]{32}|cart.token|nonce|@|04524|03187|cookie|bearer|customer_id",
        )
