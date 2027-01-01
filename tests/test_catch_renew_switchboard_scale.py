"""Offline checks of measured responses, including unfavourable controls."""

import unittest

from optional import catch_renew_switchboard_scale as scale


class TestScale(unittest.TestCase):
    def test_response_accounting(self):
        report = scale.check()
        for n, methods in report["sizes"].items():
            expected = 24 * int(n)
            for name, phases in methods.items():
                result = phases["change"]
                self.assertEqual(result["deliveries"], expected)
                self.assertEqual(result["reads"], expected if name == "direct" else 24)
                combined = result["clientResponse"]
                if name != "direct":
                    combined += result["originResponse"]
                self.assertEqual(result["allResponse"], combined)
        control = report["sizes"]["128"]
        self.assertEqual(
            control["sse80"]["change"]["reads"], control["shared"]["change"]["reads"]
        )
        self.assertGreater(
            control["sse80"]["change"]["clientBody"],
            control["shared"]["change"]["clientBody"],
        )
        self.assertGreater(
            control["sse80"]["change"]["p95us"], control["shared"]["change"]["p95us"]
        )

    def test_disconnect_coalescing_and_blocked_reader(self):
        report = scale.check()
        self.assertEqual(report["burst"]["observedChanges"], 8)
        self.assertEqual(report["burst"]["priorDuplicates"], 0)
        self.assertEqual(report["slow"]["deliveries"], 520)
        self.assertEqual(report["slow"]["firstWithoutStalled"], 39)

    def test_heartbeat_counts(self):
        report = scale.check()
        arms = report["idle"]["arms"]
        self.assertEqual(arms["2"]["heartbeatBytes"], 8 * 25 * 13)
        self.assertEqual(arms["25"]["heartbeatBytes"], 8 * 2 * 13)
        self.assertGreater(
            arms["2"]["changeResponse"], arms["direct"]["changeResponse"]
        )
        self.assertLess(arms["25"]["changeResponse"], arms["direct"]["changeResponse"])
        self.assertGreater(
            arms["25"]["openResponse"] + arms["25"]["changeResponse"],
            2 * arms["direct"]["changeResponse"],
        )

    def test_corruptions_rejected_without_pin(self):
        for bad in (
            "source",
            "order",
            "missing",
            "extra",
            "header",
            "origin",
            "duration",
            "revision",
            "disconnect",
        ):
            with self.subTest(bad=bad):
                data = scale.pinned(scale.RECORDED, scale.PIN)
                phase = data["trials"][0]["phases"][1]
                if bad == "source":
                    data["source"].clear()
                if bad == "order":
                    data["trials"].reverse()
                if bad == "missing":
                    phase["us"].pop()
                if bad == "extra":
                    phase["frames"][0].append(1)
                if bad == "header":
                    phase["received_headers"] = 0
                if bad == "origin":
                    phase["origin_bytes"] = 0
                if bad == "duration":
                    phase["us"][0] = True
                if bad == "revision":
                    data["reconnect"]["burst"]["frames"][0] = [20]
                if bad == "disconnect":
                    data["blocked"][-1]["connected"] = 9
                with self.assertRaises(ValueError):
                    scale.derive(data)

    def test_percentile_and_boundaries(self):
        summary = scale.timing([50_000] * 19 + [250_001])
        self.assertEqual(summary["p95us"], 50_000)
        self.assertEqual(summary["within50ms"], 19)
        self.assertEqual(summary["within250ms"], 19)
        self.assertEqual(scale.timing([250_000])["within250ms"], 1)
