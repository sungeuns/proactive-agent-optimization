"""Offline control and framebuffer checks. No display or D-Bus access."""

import json
import unittest
from copy import deepcopy
from itertools import pairwise

from optional import receipt_native as lab


class LostReply(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = json.loads(lab.REPORT.read_bytes())

    def test_timeout_never_uses_zero_as_expired(self):
        self.assertEqual(lab.timeout("tag_left", "active", 1, 400), 380)
        self.assertEqual(lab.timeout("tag_left", "active", 1, 779), 1)
        for t in [780, 900, 1020]:
            self.assertIsNone(lab.timeout("tag_left", "active", 1, t))
        self.assertIsNone(lab.timeout("hold", "active", 1, 400))
        self.assertIsNone(lab.timeout("new_full", "absent", 0, 40))

    def test_identical_queued_pair_is_not_two_screen_episodes(self):
        samples = [
            [i, "exact" if 100 <= i <= 900 else "blank"] for i in range(-50, 1001, 50)
        ]
        row = {"samples": samples, "after": [565, 1, 1]}
        score = lab.score(row)
        self.assertTrue(score["coverage"])
        self.assertTrue(score["past_end"])
        self.assertTrue(score["queued_pair"])
        self.assertEqual(score["episodes"], 1)
        samples[6][1] = "unknown"
        self.assertFalse(lab.score(row)["coverage"])
        samples[6][1] = "blank"
        self.assertEqual(lab.score(row)["episodes"], 2)

    def test_archived_native_evidence(self):
        for trial in (self.report, self.report["first_run"]):
            lab.verify(trial)
            for block in trial["blocks"]:
                rows = {row["policy"]: row for row in block["rows"]}
                scenario = block["scenario"]
                tagged = rows["tag_left"]["score"]
                if scenario == "active":
                    self.assertEqual(rows["new_left"]["after"][1:], [1, 1])
                    self.assertEqual(rows["tag_left"]["after"][1:], [1, 0])
                    self.assertTrue(rows["tag_full"]["score"]["past_end"])
                    self.assertFalse(tagged["past_end"])
                elif scenario == "gone":
                    self.assertEqual(tagged["episodes"], 2)
                    self.assertEqual(rows["hold"]["score"]["episodes"], 1)
                elif scenario == "paused":
                    self.assertTrue(all(r["score"]["past_end"] for r in rows.values()))
                elif scenario == "absent":
                    self.assertTrue(tagged["on_time"])
                    self.assertFalse(rows["hold"]["score"]["on_time"])
                else:
                    self.assertIsNone(rows["tag_left"]["attempts"][1]["flushed"])
                    self.assertTrue(rows["tag_full"]["score"]["past_end"])

    def test_incomplete_coverage_is_reported(self):
        self.assertEqual(self.report["queue_calibration"], [True] * 5)
        for trial in (self.report["first_run"], self.report):
            rows = [row for block in trial["blocks"] for row in block["rows"]]
            self.assertEqual(len(rows), 75)
            for row in rows:
                samples = row["samples"]
                classified = all(state in ("exact", "blank") for _, state in samples)
                dense = all(b[0] - a[0] <= 80 for a, b in pairwise(samples))
                self.assertEqual(row["score"]["coverage"], classified and dense)
        for block in self.report["blocks"]:
            if block["scenario"] != "paused":
                self.assertTrue(all(row["score"]["coverage"] for row in block["rows"]))

    def test_reject_tampered_trace(self):
        damaged = deepcopy(self.report)
        damaged["blocks"][0]["rows"][0]["score"]["episodes"] = 99
        with self.assertRaises(ValueError):
            lab.verify(damaged)
