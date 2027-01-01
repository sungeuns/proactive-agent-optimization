"""Offline audit of pinned OpenClaw callbacks and a separate local watch replay."""

import copy
import json
import unittest
from collections import Counter

from optional.clock_jobs import REPORT, analyze, replay


class ClockJobs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.runs = json.loads(REPORT.read_bytes())["runs"]

    def test_lifecycle_and_summary(self):
        self.assertEqual(len(self.runs), 2)
        self.assertEqual(
            len(self.runs), len({run["trace"]["seed"]["origin"] for run in self.runs})
        )
        for run in self.runs:
            raw = run["trace"]
            self.assertEqual(analyze(raw), run["summary"])
            seed, resume = raw["seed"], raw["resume"]
            self.assertEqual(
                Counter(n["action"] for n in seed["notices"]),
                Counter(added=16, updated=1, removed=1),
            )
            self.assertEqual(set(resume["interim"]["pending"]), {"missed"})
            self.assertEqual(resume["before"]["replace"]["at"], raw["updated"])
            self.assertNotIn("revoked", resume["before"])
            self.assertGreater(
                resume["before"]["missed"]["next"], resume["started"] + 110000
            )
            for job in resume["before"]:
                events = [
                    n
                    for n in resume["notices"]
                    if n["job"] == job and n["action"] != "scheduled"
                ]
                self.assertEqual(
                    [event["action"] for event in events],
                    ["started", "finished", "removed"],
                )
                self.assertEqual(events[1]["status"], "ok")
            self.assertEqual(raw["audit"]["notices"], [])

    def test_only_eligible_unique_grants_reach_inbox(self):
        for run in self.runs:
            summary = run["summary"]
            self.assertEqual(summary["active_scopes"], 14)
            self.assertEqual(len(summary["callback_lag_ms"]), 15)
            for seconds, arms in summary["synthetic_windows_s"].items():
                recovered = arms["startup_and_callback"]
                direct = arms["callback_only"]
                lag = summary["startup_recheck_lag_ms"]
                for arm in arms.values():
                    self.assertNotIn("revoked", arm["read_at_ms"])
                    self.assertIn("repeat", arm["read_at_ms"])
                    self.assertEqual(arm["inbox"] + len(arm["missing"]), 14)
                self.assertEqual(
                    "missed" in recovered["missing"], lag >= int(seconds) * 1000
                )
                self.assertEqual("missed" in direct["missing"], int(seconds) < 180)
                self.assertEqual(
                    "missed" in arms["startup_and_callback_read_1s"]["missing"],
                    lag + 1000 >= int(seconds) * 1000,
                )

    def test_response_on_exclusive_deadline_and_injected_stale_callback(self):
        trace = copy.deepcopy(self.runs[0]["trace"])
        trace["resume"]["rows"].extend(
            [
                {"job": "revoked", "begin": 11000},
                {"job": "replace", "begin": 10000},
                {"job": "missed", "begin": 6000},
            ]
        )
        margin = 6000 - trace["resume"]["started"]
        self.assertGreater(margin, 0)
        for delta in (-1, 0):
            result = replay(trace, 4, startup=True, read_ms=margin + delta)
            self.assertNotIn("revoked", result["read_at_ms"])
            self.assertGreaterEqual(result["read_at_ms"]["replace"], 11000)
            self.assertEqual("missed" in result["missing"], delta == 0)
            self.assertEqual(len(result["read_at_ms"]), 14)
        self.assertNotIn("missed", replay(trace, 4, startup=False)["read_at_ms"])

    def test_reject_altered_clock_evidence(self):
        trace = copy.deepcopy(self.runs[0]["trace"])
        trace["resume"]["rows"][0]["scheduled"] -= 1
        with self.assertRaises(ValueError):
            analyze(trace)
