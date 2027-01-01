"""Audit recorded local requests, screen frames and cost counterexamples offline."""

import copy
import json
import unittest

from optional import pulse_live, pulse_replay
from tools import pin_kit


class PulseTrial(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.live = json.loads(pulse_live.PATH.read_bytes())
        cls.replay = json.loads(pulse_replay.OUT.read_bytes())

    def test_restart_fee_only_and_real_screen(self):
        outcome = pulse_live.verify(self.live)
        self.assertEqual(outcome["quiet"], 94)
        self.assertLess(outcome["refresh_ms"], outcome["after_fee_ms"])

    def test_forged_or_mistimed_results_rejected(self):
        for previous, path, new in [
            (True, ["checks", 1, "state", "plan", "reused"], False),
            (3000, ["after", 2, "cart", "shipping"], 4000),
            ("expected", ["checks", 2, "frames", -1, 1], "other"),
            (False, ["traffic", 7, "cookie"], True),
            (
                "accepted",
                ["checks", 2, "state", "plan", "events", 0, "receipt"],
                "failed",
            ),
            ("ow-signal-1", ["traffic", 2, "rows", "format"], "old"),
            (0, ["orders"], 1),
        ]:
            with self.subTest(path=path):
                manipulated = copy.deepcopy(self.live)
                ref = manipulated
                for k in path[:-1]:
                    ref = ref[k]
                self.assertEqual(previous, ref[path[-1]])
                ref[path[-1]] = new
                with self.assertRaises(ValueError):
                    pulse_live.verify(manipulated)

    def test_missing_events_are_distinct_from_missing_liveness(self):
        pulse_replay.verify(self.replay)
        summaries = {
            k: pulse_replay.totals(self.replay, k)["pulse"] for k in pulse_replay.CASES
        }
        self.assertEqual(summaries["lost_short"]["missed"], 2)
        self.assertEqual(summaries["lost_long"]["delay"], 180)
        self.assertEqual(summaries["dead"]["missed"], 0)
        self.assertGreater(summaries["stale"]["dynamic"], 6102)
        self.assertGreater(
            summaries["churn"]["bytes"], summaries["sparse"]["bytes"] * 10
        )

    def test_hour_costs_include_registration_generation_and_all_downloads(self):
        rows = pulse_replay.totals(self.replay)
        self.assertEqual(
            [rows[k]["dynamic"] for k in ("direct", "board", "pulse")], [6102, 564, 217]
        )
        self.assertEqual(
            [rows[k]["bytes"] for k in ("direct", "board", "pulse")],
            [4150374, 22447082, 1586682],
        )
        self.assertEqual(rows["pulse"]["client"], 6304)
        self.assertEqual(rows["pulse"]["api"], 4)
        self.assertEqual(self.replay["seller"]["sparse"]["writes"], 1852)

    def test_page_uses_the_preserved_cohorts(self):
        scenarios = json.loads(pin_kit.signals())
        self.assertEqual(len(scenarios), 10)
        for key in pulse_replay.CASES:
            for width in self.replay["results"][key]:
                arms = pulse_replay.totals(self.replay, key, int(width))
                self.assertEqual(
                    scenarios[key + width],
                    [
                        [
                            arms[mode][k]
                            for k in (
                                "hits",
                                "dynamic",
                                "client",
                                "bytes",
                                "publisher",
                                "delay",
                            )
                        ]
                        for mode in ("direct", "board", "pulse")
                    ],
                )
