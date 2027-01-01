"""Recheck recorded private Dunst observations with no desktop or bus access."""

import json
import unittest
from copy import deepcopy

from optional import resend_client as lab


class ResendClientTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = json.loads(lab.OUT.read_bytes())
        cls.scores = lab.verify(cls.raw)

    def test_readable_coverage(self):
        runs = self.raw["runs"]
        self.assertEqual(len(runs), 33)
        self.assertEqual(sum(len(r["samples"]) for r in runs), 3570)
        samples = [s for g in self.scores.values() for s in g]
        self.assertEqual(sum(s["covered"] for s in samples), 32)
        self.assertEqual(max(s["gap"] for s in samples), 15)
        self.assertEqual(sum(s["unknown"] for s in samples), 1)
        self.assertEqual(sum(s["covered"] for s in self.scores["new"]), 2)

    def test_one_offer_and_no_correction(self):
        for mode in (
            "close",
            "restart",
            "forgot",
            "pending",
            "committed",
            "sweep",
            "ttl",
        ):
            for s in self.scores[mode]:
                self.assertFalse(s["returned"])
                self.assertIsNone(s["first_cancel"])
                self.assertEqual(s["notify_calls"], 1)

    def test_only_blind_replay_reshows_offer(self):
        for mode, scores in self.scores.items():
            for s in scores:
                self.assertEqual(s["returned"], mode == "blind")
                if mode == "blind":
                    self.assertEqual(s["notify_calls"], 4)
                    self.assertGreater(s["last_offer"], 800)
                    self.assertLess(s["first_cancel"], 20)

    def test_close_after_restart_and_recovery(self):
        for mode, lo, hi in (
            ("close", 3, 6),
            ("restart", 59, 121),
            ("forgot", 480, 483),
            ("committed", 480, 484),
            ("pending", 131, 137),
            ("sweep", 59, 90),
        ):
            data = [s["first_clear"] for s in self.scores[mode]]
            self.assertEqual((min(data), max(data)), (lo, hi))

    def test_replacement_vs_queued_correction(self):
        for r in self.raw["runs"]:
            mode = r["mode"]
            if mode not in ("replace", "restart_replace", "new"):
                continue
            s = lab.score(r)
            self.assertEqual(s["notify_calls"], 2)
            self.assertEqual(s["first_clear"], s["first_cancel"])
            self.assertEqual(r["queues"][0], [1, int(mode == "new")])
            self.assertEqual(s["first_cancel"] > 400, mode == "new")
            self.assertEqual(r["trace"][0][-1] == r["trace"][1][-1], mode != "new")

    def test_holes_cannot_be_scored_as_clean(self):
        row = {
            "samples": [[-50, "offer"], [0, "unknown"], [40, "blank"], [950, "blank"]],
            "trace": [],
        }
        got = lab.score(row)
        self.assertFalse(got["covered"])
        self.assertEqual(got["first_clear"], 40)
        self.assertEqual(got["unknown"], 1)

    def test_receipt_and_replay_controls(self):
        for mode in lab.MODES:
            if mode != "blind":
                self.assertEqual(lab.action(mode, 2, 1, False, True), "skip")
                self.assertEqual(lab.action(mode, 2, 2, False, True), "skip")
        self.assertEqual(lab.action("pending", 2, 2, True, True), "close")
        self.assertEqual(lab.action("restart", 1, 2, False, False), "no_id")

    def test_reject_inconsistent_traces(self):
        for field, index, key, value in (
            ("trace", 1, 3, 0),
            ("trace", 2, 0, "replace"),
            ("samples", 1, 0, -700),
            ("queues", 1, 0, 4),
        ):
            raw = deepcopy(self.raw)
            row = next(r for r in raw["runs"] if r["mode"] == "replace")
            row[field][index][key] = value
            with self.assertRaises(ValueError):
                lab.verify(raw)
