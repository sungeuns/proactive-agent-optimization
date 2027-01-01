"""Validate the bounded change list and the actual cost controls, offline."""

import copy
import json
import unittest

from optional import trail_replay as trail
from tools import pin_kit


class ChangeList(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(trail.OUT.read_bytes())

    def test_campaigns(self):
        self.assertEqual(len(trail.verify(self.data)), 14)
        self.assertEqual(sum(len(v) for v in self.data["results"].values()), 16)

    def test_two_updates_before_poll(self):
        before = self.data["without_via"]
        after = trail.summary(self.data, "rush")["changes"]
        self.assertEqual((before["static"], after["static"]), (5900, 100))
        self.assertGreater(before["bytes"], 10 * after["bytes"])
        for key in ("api", "pulses", "hits", "missed", "wrong"):
            self.assertEqual(before[key], after[key])
        # The sender only covers one skipped revision. The next miss forces a reload.
        fast = trail.summary(self.data, "storm")
        self.assertEqual(fast["changes"]["static"], 5900)
        self.assertGreater(fast["changes"]["bytes"], fast["old"]["bytes"])

    def test_compression_and_byte_accounting(self):
        one = trail.summary(self.data, "churn")
        new = one["changes"]
        control = one["frequent"]
        self.assertEqual((control["dynamic"], new["dynamic"]), (264, 264))
        self.assertEqual((control["bytes"], new["bytes"]), (23503182, 1728682))
        self.assertEqual((control["client"], new["client"]), (12004, 6204))
        self.assertGreater(control["bytes"], 13 * new["bytes"])
        self.assertLess(control["compressed"], 5 * new["compressed"])
        self.assertEqual(new["sql"], 60 * 760 + 4 * 67)
        self.assertEqual(one["direct"]["sql"], 5902 * 66)

    def test_recovery_comes_from_interval(self):
        lost = trail.summary(self.data, "lost_short")
        self.assertEqual([r["hits"] for r in lost.values()], [2, 2, 0, 2, 2])
        self.assertEqual(lost["frequent"]["builds"], lost["changes"]["builds"])
        self.assertGreater(lost["changes"]["bytes"], lost["frequent"]["bytes"])
        self.assertEqual(trail.summary(self.data, "lost_long")["old"]["delay"], 180)

    def test_16th_and_17th_products(self):
        edge = trail.summary(self.data, "wave16")
        over = trail.summary(self.data, "wave17")
        self.assertEqual(edge["changes"]["static"], 100)
        self.assertEqual(over["changes"]["static"], 5800)
        self.assertGreater(edge["changes"]["bytes"], edge["direct"]["bytes"])
        self.assertLess(edge["changes"]["compressed"], edge["direct"]["compressed"])
        self.assertEqual(edge["changes"]["hits"], over["changes"]["hits"])

    def test_independent_phase_grid(self):
        for duration, checks in self.data["phase"].items():
            for seconds, case in checks.items():
                # For each merchant phase, the next device slot has 60 possible offsets.
                offsets = [
                    w + o + 1 for w in range(1, 1 + int(seconds)) for o in range(60)
                ]
                self.assertEqual(case["cases"], len(offsets))
                self.assertEqual(case["worst"], max(offsets))
                self.assertEqual(
                    case["margin"], sum(v + 60 <= int(duration) for v in offsets)
                )
                self.assertEqual(
                    case["visible"], sum(v < int(duration) for v in offsets)
                )
        self.assertEqual(self.data["phase"]["180"]["90"]["margin"], 4935)

    def test_same_targets_and_counts_rendered(self):
        content = json.loads(pin_kit.trail())
        self.assertEqual(content["phase"], self.data["phase"])
        self.assertEqual(len(content["cases"]), 16)
        for case, groups in self.data["results"].items():
            for width in groups:
                arms = trail.summary(self.data, case, int(width))
                for arm, row in content["cases"][case + width].items():
                    self.assertEqual(row, {k: arms[arm][k] for k in row})

    def test_reject_nonmatching_arm(self):
        for field in ("hits", "api", "builds", "unknown", "wrong", "missed", "delay"):
            report = copy.deepcopy(self.data)
            if field == "builds":
                report["counts"]["churn"]["changes"] += 1
            else:
                report["results"]["churn"]["1"]["changes"][field] += 1
            with self.subTest(field=field), self.assertRaises(ValueError):
                trail.verify(report)
