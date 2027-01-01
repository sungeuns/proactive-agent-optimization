"""Offline replay of the pinned synthetic native UCP observations."""

import json
import unittest

from optional.woo import quote_ucp as ucp


class NativeCheckout(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(ucp.OUT.read_bytes())

    def test_one_destination_only_and_no_cart_or_budget(self):
        guest = ucp.Native(0, "local", 7, None, [0])
        self.assertEqual(guest.path("batch"), "/wc/ucp/v1/checkout-sessions")
        for route in ("cart", "checkout-sessions/complete", "cart/add-item"):
            with self.assertRaises(RuntimeError):
                guest.path(route)
        guest.trace.append({})
        with self.assertRaises(RuntimeError):
            guest.path("batch")
        for p in ucp.PROFILES:
            body = ucp.payload(7, "JP", "save10", p)
            keys = {"line_items", "discounts"}
            if p != "none":
                keys.update({"shipping_address", "billing_address"})
                self.assertEqual(body["shipping_address"]["address_country"], "JP")
            if p == "full":
                keys.add("buyer")
            self.assertEqual(set(body), keys)
        with self.assertRaises(RuntimeError):
            ucp.payload(7, "DE", "save10", "full")

    def test_matched_cart_reference_and_post_hoc_threshold(self):
        ucp.check(self.data)
        for zipped in (False, True):
            for i, profile in enumerate(ucp.PROFILES):
                s = ucp.summary(self.data, profile, zipped)
                self.assertEqual(
                    (s["cases"], s["accepted"], s["sessions"], s["keys"]),
                    (22, 14, 20, 20),
                )
                self.assertEqual(s["total_matches"], (11, 14, 14)[i])
                self.assertEqual(s["false_positive"], (2, 0, 0)[i])
                self.assertEqual(s["false_negative"], (1, 0, 0)[i])
                self.assertEqual(s["ready_but_rejected"], (0, 0, 6)[i])

    def test_omitted_delivery_rate_is_not_positive_evidence(self):
        free = [row for row in self.data["rows"] if row["reference"]["shipping"] == 0]
        self.assertEqual(len(free), 6)
        for row in free:
            for run in row["runs"]:
                if run["profile"] != "none":
                    self.assertIsNone(run["observed"]["shipping"])
                    self.assertFalse(run["observed"]["delivery_detail"])
        paid = self.data["rows"][5]
        self.assertEqual(paid["reference"]["shipping"], 15000)
        self.assertIsNone(paid["runs"][0]["observed"]["shipping"])

    def test_duplicate_total_or_code_substitution_rejected(self):
        report = {
            "ucp": {"version": ucp.VERSION, "status": "success"},
            "id": "fixture",
            "status": "incomplete",
            "currency": "KRW",
            "line_items": [{"item": {"id": "7", "price": 100000}, "quantity": 1}],
            "totals": [
                {"type": k, "amount": v}
                for k, v in (
                    ("subtotal", 100000),
                    ("discount", -10000),
                    ("tax", 0),
                    ("total", 90000),
                )
            ],
            "discounts": {
                "codes": ["save10"],
                "applied": [{"code": "save10", "amount": 10000}],
            },
        }

        def read():
            return ucp.evidence(201, report, 7, "save10", 100000)

        self.assertNotIn("id", read())
        report["totals"].append({"type": "tax", "amount": 0})
        with self.assertRaises(RuntimeError):
            read()
        report["totals"].pop()
        report["discounts"]["applied"][0]["code"] = "other"
        with self.assertRaises(RuntimeError):
            read()

    def test_reject_partial_pairs_and_disagreement(self):
        self.data["rows"][0]["runs"][1]["observed"]["total"] += 1
        with self.assertRaisesRegex(RuntimeError, "Compression"):
            ucp.check(self.data)
        self.data["rows"][0]["runs"].clear()
        with self.assertRaises(ValueError):
            ucp.check(self.data)

    def test_check_paired_quote_bytes_and_case_drift(self):
        wire = json.loads(ucp.OUT.with_name("quote-wire.json").read_bytes())
        self.assertEqual(ucp.compare(self.data, wire), {False: 8526, True: 8603})
        self.assertEqual(ucp.summary(self.data, "postal", False)["save10_bytes"], 37262)
        self.assertEqual(ucp.summary(self.data, "postal", True)["save10_bytes"], 24782)
        wire["rows"][0]["reference"]["shipping"] = 0
        with self.assertRaisesRegex(RuntimeError, "Unmatched reference"):
            ucp.compare(self.data, wire)

    def test_report_excludes_caller_identity_and_session_handles(self):
        raw = ucp.OUT.read_text()
        for marker in (
            "http://",
            "https://",
            "@",
            "Idempotency-Key",
            "Cart-Token",
            '"id":',
            '"token":',
            '"postal_code":',
            '"buyer":',
            '"address_country":',
        ):
            self.assertNotIn(marker, raw)
