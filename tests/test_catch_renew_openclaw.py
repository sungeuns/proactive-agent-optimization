"""Check the saved host trial without loading OpenClaw or an active profile."""

import unittest
from unittest.mock import patch

from optional import catch_renew_openclaw as host
from tools import offerwatch_renew_lookup as lookup


class OpenClawReconnect(unittest.TestCase):
    def setUp(self):
        self.report = host.read()
        self.checks = self.report["checks"]
        self.sessions = self.checks["sessions"]

    def test_plain_verification_uses_no_process_or_local_artifact(self):
        with patch.object(host, "measure", side_effect=AssertionError):
            self.assertEqual(host.read(), self.report)
        self.assertTrue(self.checks["temporary_config"])
        self.assertTrue(self.checks["readonly_inputs"])
        self.assertEqual(self.checks["interfaces"], ["lo"])
        self.assertFalse(self.checks["live_gateway"])
        self.assertEqual(self.checks["model_calls"], 0)

    def test_recompute_three_healthy_reads_and_personal_cutoff(self):
        fixture = host.ROOT / "examples/renew-calendar/shift.csv"
        rows = fixture.read_bytes().splitlines(keepends=True)
        for stage, count in (("first", 17), ("resume", 25), ("restored", 33)):
            with self.subTest(stage=stage):
                card = lookup.calendar.pack(b"".join(rows[:count]))
                data = self.sessions[stage]
                self.assertEqual((data["tools"], data["resources"]), (0, 1))
                self.assertEqual(data["bytes"], len(card))
                selection = lookup.from_packet(
                    card, since=1767225600100, watched=["BAG", "BOX"], slots=2
                )
                self.assertEqual(data["end"], selection["observed_ms"][1])
                self.assertEqual(data["check"], selection["check"])
        new = lookup.from_packet(
            lookup.calendar.pack(fixture.read_bytes()),
            since=self.sessions["resume"]["end"],
            watched=["BAG", "BOX"],
            slots=2,
        )
        self.assertEqual(new["check"], self.sessions["restored"]["after_resume"])
        self.assertEqual(new["check"], ["BOX"])

    def test_same_length_counterfactual_is_not_a_host_read(self):
        original = (host.ROOT / "examples/renew-calendar/shift.csv").read_bytes()
        changed = original.replace(
            b"BAG,1767830400000,1767830400100,120000,120000",
            b"BAG,1767830400000,1767830400100,120000,110000",
        )
        self.assertNotEqual(original, changed)
        self.assertEqual(len(original), len(changed))
        candidates = lookup.from_packet(
            lookup.calendar.pack(changed),
            since=1767225600100,
            watched=["BAG", "BOX"],
            slots=2,
        )
        self.assertEqual(self.sessions["edited"], {"status": "hold"})
        self.assertEqual(self.sessions["restored"]["check"], ["BAG", "BOX"])
        self.assertEqual(self.checks["if_edited"], candidates["check"])

    def test_reject_changed_record_or_unexpected_private_field(self):
        for key, value in (
            ("bundle", "0" * 64),
            ("interfaces", ["lo", "eth0"]),
            ("model_calls", False),
            ("personal_budget", 100000),
        ):
            with self.subTest(key=key), self.assertRaises(ValueError):
                doc = host.read()
                doc["checks"][key] = value
                host.check(doc)
        self.sessions["edited"] = {"check": ["BOX"]}
        with self.assertRaises(ValueError):
            host.check(self.report)
