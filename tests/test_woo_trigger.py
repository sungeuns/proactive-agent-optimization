"""Replay the synthetic watcher entirely in memory. Do not launch a Gateway."""

import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from optional.woo import trigger

CALL = {"verified_offer": True, "private_budget_absent": True, "no_tools": True}


class TriggerTests(unittest.TestCase):
    def simulate(self, ticks, delivery="none", tools=None):
        ticks = iter(ticks)
        fixture = SimpleNamespace(calls=[])
        root = Path("/tmp/synthetic-test-only")

        def cli(args, **options):
            self.assertEqual(args[:2], ["openclaw", "automations"])
            self.assertEqual(args[3:6], ["--port", "12345", "--json"])
            self.assertEqual(options["env"]["OPENCLAW_HOME"], str(root))
            self.assertEqual(options["env"]["OPENCLAW_SKIP_CHANNELS"], "1")
            self.assertNotIn("OPENCLAW_GATEWAY_TOKEN", options["env"])
            response = {"id": "synthetic"}
            if args[2] == "add":
                self.assertIn("--no-deliver", args)
                self.assertEqual(args[args.index("--tools") + 1], "")
                self.assertEqual(options["input"], trigger.SCRIPT)
            else:
                self.assertEqual(args[2], "get")
                tick = next(ticks)
                if tick == 2:
                    fixture.calls.append(CALL)
                response.update(
                    enabled=True,
                    delivery={"mode": delivery},
                    payload={"toolsAllow": [] if tools is None else tools},
                    state={"triggerState": {"tick": tick}},
                )
            return SimpleNamespace(returncode=0, stdout=json.dumps(response))

        with (
            patch.object(trigger.subprocess, "run", side_effect=cli),
            patch.object(trigger.time, "sleep"),
        ):
            samples = trigger.observe(root, 12345, fixture)
        return trigger.summarize("2026.12.12", samples, fixture.calls)

    def test_repeated_state_reads_do_not_count_as_evaluations(self):
        result = self.simulate([0, 1, 1, 2, 3])
        self.assertEqual(result, json.loads(trigger.REPORT.read_bytes()))
        self.assertEqual(result["cumulative_requests"], [0, 1, 1])
        self.assertEqual(result["merchant_reads"], 0)
        self.assertNotIn("synthetic-test-only", json.dumps(result))

    def test_skip_delivery_or_tools_invalidates_the_run(self):
        with self.assertRaises(ValueError):
            self.simulate([1, 3])
        with self.assertRaises(ValueError):
            self.simulate([1], delivery="announce")
        with self.assertRaises(ValueError):
            self.simulate([1], tools=["web_search"])

    def test_bad_provider_input_or_duplicate_call_is_rejected(self):
        for calls in [[], [CALL, CALL], *[[CALL | {key: False}] for key in CALL]]:
            with self.assertRaises(ValueError):
                trigger.summarize("2026.12.12", [0, 1, 1], calls)
        for trace in [[0, 0, 1], [1, 1, 1], [0, 1, 2], [0, 1]]:
            with self.assertRaises(ValueError):
                trigger.summarize("2026.12.12", trace, [CALL])

    def test_only_isolated_loopback_can_launch_a_gateway(self):
        with (
            patch.object(trigger.socket, "if_nameindex", return_value=[(2, "eth0")]),
            patch.object(trigger, "isolated_gateway") as gateway,
            self.assertRaises(ValueError),
        ):
            trigger.inside()
        gateway.assert_not_called()
