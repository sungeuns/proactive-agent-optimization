"""Offline replay of the archived Woo seller ZIP trial."""

import json
import unittest

from optional.board_publish import PATH, grade


class SellerArchive(unittest.TestCase):
    def setUp(self):
        self.report = json.loads(PATH.read_bytes())
        self.steps = self.report["steps"]

    def test_shipping_alone_crosses_limit_matches_nine_guest_carts(self):
        self.assertEqual(grade(self.report), [101000, 101000, 100000])
        self.assertEqual(sum(s["gets"] for s in self.steps), 3)
        self.assertEqual(sum(len(s["carts"]) for s in self.steps), 9)
        before, after = [json.loads(s["files"]["json"])["rows"] for s in self.steps[1:]]
        self.assertEqual(before[:2], after[:2])
        self.assertEqual(before[2][:3], after[2][:3])
        self.assertEqual(before[2][3] - after[2][3], 1000)
        self.assertEqual(before[2][-1], after[2][-1])

    def test_only_public_fields_visible(self):
        for step in self.steps:
            for text in step["files"].values():
                self.assertNotRegex(
                    text,
                    r"[0-9a-f]{32}|offerwatch_check|offerwatch-delivery|127\.0\.0\.1|shipping_address|coupon|authorization|cookie|\.pem",
                )
                self.assertNotIn("PARCEL-04", text)

    def test_previous_generation_in_one_format_is_rejected(self):
        for suffix in ("txt", "html", "json"):
            with self.subTest(suffix=suffix):
                files = self.steps[-1]["files"]
                previous = files[suffix]
                files[suffix] = self.steps[1]["files"][suffix]
                with self.assertRaises(ValueError):
                    grade(self.report)
                files[suffix] = previous

    def test_cart_total_disagreement_is_rejected(self):
        self.steps[2]["carts"][2]["cart"]["total"] += 1
        with self.assertRaises(ValueError):
            grade(self.report)

    def test_failed_tls_must_leave_last_publication_untouched(self):
        self.report["failed_ca"]["preserved"] = False
        with self.assertRaises(ValueError):
            grade(self.report)

    def test_missing_request_echo_is_rejected(self):
        self.steps[1]["echo"] = False
        with self.assertRaises(ValueError):
            grade(self.report)
