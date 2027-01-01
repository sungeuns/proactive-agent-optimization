"""Checks against saved OpenClaw observations and the role-free sentence control."""

import hashlib
import json
import unittest

from optional import unseen, unseen_hint, unseen_repeat


class BlindComparison(unittest.TestCase):
    def test_readers_locked_before_scoring(self):
        plan = (unseen.ROOT / "research/unseen-plan.ko.md").read_text()
        for path in unseen.LOCKED:
            self.assertIn(
                hashlib.sha256(unseen.locked_bytes(unseen.ROOT / path)).hexdigest(),
                plan,
            )

    def test_blind_first_round(self):
        result = json.loads(unseen.REPORT.read_bytes())
        unseen.verify(result)
        metrics = result["summary"]
        self.assertEqual(metrics["inputs"], 1344)
        self.assertEqual(metrics["counts"]["identical"], 768)
        self.assertEqual(metrics["counts"]["stress_tested"], 240)
        self.assertFalse(any(metrics["stress_accepted"].values()))
        for name, correct in {
            "four": 0,
            "plain": 168,
            "shape": 188,
            "with_price": 230,
            "marked": 240,
            "reviewed": 180,
        }.items():
            got = metrics["outcomes"][name]
            self.assertEqual(got.get("correct", 0), correct)
            self.assertEqual(got["silent"], 384)
            self.assertEqual(got.get("miss", 0) + correct, 256)
            self.assertNotIn("misread", got)

    def test_repair_in_both_modes(self):
        result = json.loads(unseen_hint.REPORT.read_bytes())
        unseen_hint.verify(result)
        self.assertEqual(len(result["capture"]["fetched"]), 2856)
        for mode in unseen_hint.MODES:
            for arm, num in zip(unseen_hint.ARMS, (168, 180, 240, 256), strict=True):
                row = result["summary"][f"{mode}-{arm}"]
                self.assertEqual(row["correct"], num)
                self.assertEqual(row["verbatim"], 768)
                self.assertNotIn("wrong", row)
                self.assertNotIn("misread", row)
        result["capture"]["fetched"][0]["text"] += "x"
        with self.assertRaises(ValueError):
            unseen_hint.verify(result)

    def test_repeat_outside_development_set(self):
        result = json.loads(unseen_repeat.REPORT.read_bytes())
        unseen_repeat.verify(result)
        self.assertEqual(
            result["copy_sha256"],
            "b04a2822e121aebd5ba33a8388befb3d6ca3c07a9401389af5c2e42f0b88f507",
        )
        scores = result["summary"]["metrics"]
        self.assertEqual(result["summary"]["requests"], 1176)
        self.assertEqual(scores["plain"]["correct"], 148)
        self.assertEqual(scores["with_price"]["correct"], 206)
        self.assertEqual(scores["with_price"]["wrong"], 1)
        for mode in ("cue", "marked", "kit"):
            self.assertEqual(scores[mode], {"correct": 224, "silent": 336})
