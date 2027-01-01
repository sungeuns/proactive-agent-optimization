import hashlib
import json
import unittest

from optional.woo.basket_drift import FOLLOW, REPORT, classify, summarize, verify


class WatchComparison(unittest.TestCase):
    def setUp(self):
        self.primary = json.loads(REPORT.read_bytes())
        self.follow = json.loads(FOLLOW.read_bytes())

    def test_frozen_measurement(self):
        self.assertEqual(
            hashlib.sha256(REPORT.read_bytes()).hexdigest(),
            "386e3cdfacbc92c2e63a0d90ad073d9771ab1e4dcfcfa373d93e740bb72cc147",
        )
        self.assertEqual(
            hashlib.sha256(FOLLOW.read_bytes()).hexdigest(),
            "c9025a0c3ce27588310bbd8188b42b4880805070fdbcd581a21e6ad0da219968",
        )
        self.assertEqual(
            summarize(self.primary),
            {
                "amount_only": 30,
                "bound": 3,
                "fresh": 19,
                "fresh_calls": 91,
                "invalid": 57,
                "logically_eligible": 15,
                "match_destination": 10,
                "match_line": 17,
                "samples": 75,
                "wrong_amount": 26,
                "wrong_binding": 27,
            },
        )
        self.assertEqual(
            summarize(self.follow, supplement=True),
            {
                "amount_only": 20,
                "bound": 14,
                "fresh": 12,
                "fresh_calls": 52,
                "invalid": 19,
                "logically_eligible": 20,
                "match_destination": 20,
                "match_line": 20,
                "samples": 50,
                "wrong_amount": 6,
                "wrong_binding": 6,
            },
        )

    def test_correct_amount_does_not_establish_approved_address(self):
        row = self.primary["rows"][3]
        home = row["sessions"]["original"]["view"]
        away = row["sessions"]["away"]["view"]
        self.assertEqual(away["total"], home["total"])
        self.assertEqual(classify(home), "candidate")
        self.assertEqual(classify(away), "mismatch")
        for field, value in [
            ("coupon", False),
            ("option", "single"),
            ("units", 2),
            ("discount", 0),
            ("errors", 1),
            ("priced", False),
            ("total", 1),
            ("shipping_ok", False),
            ("available", False),
        ]:
            self.assertNotEqual(classify(home | {field: value}), "candidate")

    def test_out_of_stock_existing_total(self):
        row = self.primary["rows"][11]
        v = row["sessions"]["original"]["view"]
        self.assertEqual(row["fresh"]["quote"]["status"], "unavailable")
        self.assertEqual(
            (v["available"], v["total"], v["errors"], classify(v)),
            (True, 104999, 1, "recheck"),
        )
        self.assertEqual(
            self.primary["rows"][12]["sessions"]["original"]["view"]["errors"], 0
        )

    def test_read_while_invalid_and_skip_controls(self):
        coupon, stock = (self.follow["rows"][i] for i in (4, 10))
        for group in ("both_a", "both_b", "first", "skip_a", "skip_b"):
            c = coupon["sessions"][group]["view"]
            s = stock["sessions"][group]["view"]
            skipped = group.startswith("skip")
            self.assertEqual(c["coupon"], skipped)
            self.assertEqual(c["total"], 90000 if skipped else 100000)
            self.assertEqual(classify(c), "candidate" if skipped else "mismatch")
            self.assertEqual(classify(s), "candidate")
            self.assertEqual(s["total"], stock["fresh"]["quote"]["total"])

    def test_tampered_or_private_fields(self):
        for key, value in [
            ("total", 89999),
            ("token", "x"),
            ("coupon", 1),
            ("units", True),
            ("errors", True),
        ]:
            data = json.loads(REPORT.read_bytes())
            data["rows"][3]["sessions"]["original"]["view"][key] = value
            with self.assertRaises(RuntimeError):
                verify(data)
        self.follow["rows"][1]["sessions"]["skip_a"] = self.follow["rows"][0][
            "sessions"
        ]["skip_a"]
        with self.assertRaises(RuntimeError):
            verify(self.follow, supplement=True)

    def test_zero_orders_and_complete_sequence(self):
        self.primary["orders"] = 1
        with self.assertRaises(RuntimeError):
            verify(self.primary)
        self.follow["rows"].pop()
        with self.assertRaises(RuntimeError):
            verify(self.follow, supplement=True)
