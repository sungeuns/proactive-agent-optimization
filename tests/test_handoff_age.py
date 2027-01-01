"""Independent timing checks over stored data and synthetic boundary events."""

import json
import unittest

from optional import handoff_age as a


class HandoffAge(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = json.loads(a.REPORT.read_text())

    def test_offline_replay_detects_tampering(self):
        a.verify(self.report)
        corrupt = json.loads(a.REPORT.read_text())
        corrupt["observed"]["release_after"]["100"]["wrong"] += 1
        with self.assertRaises(ValueError):
            a.verify(corrupt)

    def test_eligible_at_cut_but_bad_by_first_observation(self):
        shown = {"goal": "B", "seen": "B", "ready": 100, "first": 115, "deadline": 250}
        self.assertFalse(a.allow(-1, 250, 100))
        self.assertFalse(a.allow(101, 250, 100))
        self.assertFalse(a.allow(100, 99, 100))
        v = a.metric([shown], 100, change=115)
        self.assertEqual(
            (v["kept"], v["late_frame"], v["wrong"], v["between"]), (1, 1, 1, 1)
        )
        self.assertEqual(a.metric([shown], 100, change=116)["correct"], 1)
        self.assertEqual(a.metric([shown], 100, delay=1)["dropped_correct"], 1)
        self.assertEqual(a.metric([shown], 250, delay=151)["original_stop"], 1)

    def test_trial_counts_against_raw_release(self):
        report = json.loads(a.evidence.RELEASE.read_text())
        observations = []
        for name, arms in report["cases"].items():
            for r in arms.values():
                if r["shown"]:
                    checked = r["result"]["alerts"][0]["checked"]
                    onset = (
                        r["start"] + r["frames"]["ticks"][r["frames"]["states"][1][0]]
                    )
                    observations.append(
                        (name, r["finished"] - checked, onset - checked)
                    )
        for t in (25, 50, 100, 150, 200, 250):
            main = self.report["observed"]["release_main"][str(t)]
            after = self.report["observed"]["release_after"][str(t)]
            self.assertEqual(
                main["correct"],
                sum(k != "after" and age <= t for k, age, _ in observations),
            )
            self.assertEqual(
                after["wrong"],
                sum(k == "after" and age <= t for k, age, _ in observations),
            )
            self.assertEqual(
                main["late_frame"],
                sum(
                    k != "after" and age <= t < first for k, age, first in observations
                ),
            )
        self.assertEqual(self.report["revoked"], 6)

    def test_control_existing_misses_and_delayed_placebo(self):
        select = self.report["observed"]["select"]["100"]
        self.assertEqual((select["correct"], select["existing_miss"]), (9, 6))
        stress = self.report["stress"]["release_main"]
        self.assertEqual(stress["delay"]["132"]["100"]["dropped_correct"], 8)
        self.assertEqual(stress["delay"]["132"]["150"]["correct"], 8)
        self.assertEqual(stress["delay"]["136"]["150"]["dropped_correct"], 8)
        self.assertEqual(stress["loss_or_raise"]["20"]["100"]["between"], 8)
