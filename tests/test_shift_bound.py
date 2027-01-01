"""Verify first-run timing envelopes without a new store or desktop session."""

import json
import unittest
from unittest.mock import patch

from optional import shift_bound as bound
from tools.sale_times import Invalid


class Bound(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = bound.report()

    def test_first_only_and_negative_controls(self):
        self.assertEqual(self.data, json.loads(bound.OUT.read_bytes()))
        self.assertEqual(self.data["eligible"], 10)
        self.assertFalse(any("release" in s for s in self.data["first_trace_sha256"]))
        measured = self.data["measured"]
        for name in ("cancel", "above"):
            self.assertFalse(any(measured["by_case"][name].values()))
            self.assertNotIn(name, self.data["start_signal"])
        hits = measured["hits"]
        self.assertEqual((hits["html"], hits["regular"], hits["latest"]), (3, 3, 10))
        self.assertEqual(hits["signal"], 9)
        self.assertFalse(measured["by_case"]["slow"]["signal"])

    def test_not_interchangeable_with_another_clock(self):
        row = bound.check.record("posted")
        row["lanes"]["regular"]["checks"][0]["next"] += 4000
        with (
            patch.object(bound.check, "record", return_value=row),
            self.assertRaises(Invalid),
        ):
            bound.report()

    def test_registration_and_minimum_display(self):
        self.assertIsNone(bound.deadline(5000, 6000, 16000, 36000))
        self.assertEqual(bound.deadline(4999, 6000, 16000, 36000), 11600)
        self.assertEqual(bound.deadline(4999, 6000, 16000, 14000), 10600)

    def test_inclusive_endpoints_ties_and_empty_grid(self):
        spans = [(1, 5), (5, 8), (7, 9), (20, 19)]
        self.assertEqual(bound.best(spans)["ranges_ms"], [[5, 5], [7, 8]])
        self.assertEqual(bound.best(spans, 4)["ranges_ms"], [[8, 8]])
        self.assertEqual(bound.best(spans, 10)["possible"], 0)
        self.assertEqual(bound.best([])["ranges_ms"], [])

    def test_enumerate_every_millisecond_directly_from_raw_clocks(self):
        # No interval sweep or computed deadline reused in this cross-check.
        for mode in ("regular", "html"):
            rows = [bound.check.record(name) for name in self.data["start_signal"]]
            counts = []
            for cadence in range(1000, 36001):
                count = 0
                for row in rows:
                    t = row["lanes"][mode]["checks"][0]["at"] + cadence
                    stop = row["end"]["result"]["due"] * 1000
                    count += row["start"]["completed"] <= t and t + 4400 <= stop
                counts.append(count)
            self.assertEqual(max(counts), 7)
            winners = [n for n, v in enumerate(counts, 1000) if v == 7]
            result = self.data["model"]["single_common_cadence"][mode]
            self.assertEqual(
                winners,
                [
                    t
                    for a, b in result["millisecond"]["ranges_ms"]
                    for t in range(a, b + 1)
                ],
            )
            self.assertEqual(
                [t // 1000 for t in winners if t % 1000 == 0], list(range(14, 19))
            )
            self.assertEqual(result["whole_second"]["ranges_ms"], [[14000, 18000]])
            self.assertEqual(result["from_registration"]["possible"], 7)

    def test_oracle_jitter_can_bridge_the_two_groups(self):
        rows = list(self.data["timing_ms"]["regular"].values())
        for step, minimum in ((1, 1642), (1000, 2233)):
            below = bound.intervals(rows, delay=minimum - 1)
            enough = bound.intervals(rows, delay=minimum)
            self.assertLess(bound.best(below, step)["possible"], 10)
            self.assertEqual(bound.best(enough, step)["possible"], 10)
        self.assertEqual(bound.best(bound.intervals(rows, delay=235))["possible"], 7)

    def test_signal_is_ideal_only_when_timely(self):
        signals = self.data["start_signal"]
        self.assertEqual(
            min(s["available_ms_from_activation"] for s in signals.values()), 5359
        )
        self.assertIsNone(signals["slow"]["quote_ms_from_activation"])
        self.assertGreater(signals["slow"]["arrival_ms"], 10000)
        curve = self.data["model"]["start_signal_possible_by_delay_to_quote_ms"]
        self.assertEqual(
            [curve[n] for n in ("0", "5359", "5360", "5381")], [10, 10, 9, 0]
        )
