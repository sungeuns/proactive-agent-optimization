import json
import unittest
from unittest.mock import patch

from optional import catch_field_host as lab


class Host(unittest.TestCase):
    def setUp(self):
        self.data = lab.read()
        self.sessions = self.data["checks"]["sessions"]

    def test_offline_needs_no_package_or_host(self):
        with (
            patch.object(lab, "bundle", side_effect=AssertionError),
            patch.object(lab, "sandbox", side_effect=AssertionError),
        ):
            self.assertEqual(lab.read(), self.data)
        self.assertNotIn("ticket", json.dumps(self.data))

    def test_runtime_boundaries(self):
        evidence = self.data["checks"]
        self.assertEqual(evidence["interfaces"], ["lo"])
        self.assertFalse(evidence["live_gateway"])
        self.assertEqual(evidence["tools"], 0)
        self.assertEqual(evidence["templates"], 1)
        self.assertEqual(evidence["model_calls"], 0)
        self.assertTrue(evidence["temporary_config"])
        self.assertTrue(evidence["readonly_inputs"])

    def test_full_then_partial_recovery(self):
        self.assertEqual(self.sessions["enroll"]["reads"], 1)
        first, repeat = self.sessions["resume"]["operations"]
        self.assertEqual(first["removed"], ["S0002"])
        self.assertEqual(first["replies"], {"S0001": "local_card"})
        self.assertEqual(repeat["kind"], "same")
        self.assertFalse(repeat["replies"])
        for key in ("resume", "large"):
            case = self.sessions[key]
            self.assertLess(case["operations"][0]["bytes"], case["full_bytes"])

    def test_evicted_and_cancel_pending(self):
        [event] = self.sessions["evicted"]["operations"]
        self.assertEqual(event["kind"], "full")
        self.assertEqual(
            event["replies"],
            {"S0005": "local_card", "S0007": "pending", "S0008": "over"},
        )
        for name in ("wait", "each", "timer"):
            first = self.sessions[name]["operations"][0]
            self.assertEqual(first["stale"], "spent")
            self.assertEqual(first["removed"], ["S0007"])

    def test_no_automatic_reads_detected(self):
        for name in ("wait", "each", "timer"):
            case = self.sessions[name]
            self.assertEqual(case["traced_reads"], case["reads"])
            self.assertEqual(case["subscribe"] + case["listen"], 0)
            self.assertEqual(case["subscription_methods"], [])
            if name != "timer":
                self.assertEqual(case["idle_reads"], [0, 0])

    def test_temporary_offer_and_timer(self):
        def cards(name):
            return [
                k
                for row in self.sessions[name]["operations"]
                for k, v in row["replies"].items()
                if v == "local_card"
            ]

        self.assertEqual(cards("wait"), ["S0009"])
        self.assertEqual(cards("each"), ["S0009", "S0010"])
        self.assertEqual(cards("timer"), cards("each"))
        self.assertEqual(
            [r["kind"] for r in self.sessions["timer"]["operations"]],
            ["delta", "same", "delta", "same"],
        )

    def test_invalid_receipts(self):
        for field, value in (
            ("removed", []),
            ("bytes", 1),
            ("stale", "spent"),
            ("tick", 1),
            ("replies", {}),
        ):
            with self.subTest(field=field), self.assertRaises(ValueError):
                data = lab.read()
                data["checks"]["sessions"]["resume"]["operations"][0][field] = value
                lab.check(data)

    def test_sources_and_privacy_guard(self):
        self.data["sources"]["worker"] = "0" * 64
        with self.assertRaises(ValueError):
            lab.check(self.data)
        self.data = lab.read()
        self.data["checks"]["sessions"]["large"]["budget"] = 100000
        with self.assertRaises(ValueError):
            lab.check(self.data)
