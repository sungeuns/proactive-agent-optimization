"""Audit display evidence per schedule, including adverse timing and suppression."""

import unittest
from copy import deepcopy

from optional import lantern_latch_pulse_gap_rhythm_screen as trial


class ScreenTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = trial.read()
        cls.report = trial.grade(cls.doc)

    def test_outcomes_and_timing(self):
        r = self.report
        self.assertEqual((r["states"], r["carts"]), (80, 120))
        self.assertLessEqual(r["max_gap"], 100)
        self.assertGreaterEqual(r["duration"][0], 420)
        for arm, n in zip(trial.ARMS, (4, 6, 7, 9), strict=True):
            a = r["arms"][arm]
            self.assertEqual(
                (a["reads"], a["eligible"], a["single"], a["missed"]),
                (20, 16, n, 16 - n),
            )
            self.assertEqual(a["controls"], a["silent"])
            for key in (
                "duplicates",
                "wrong",
                "short",
                "late",
                "unrequested",
                "unknown",
                "unwanted",
            ):
                self.assertEqual(a[key], 0)
        self.assertEqual(r["arms"]["fixed_current"]["correct_start"], 3)

    def test_each_arm_reads_at_its_own_checkpoint(self):
        for i, case in enumerate(self.doc["cases"]):
            name = case["case"]
            times = self.report["cases"][name]["visits"]
            for arm in trial.ARMS:
                actual = [
                    t for t, row in enumerate(case["steps"], 1) if arm in row["sync"]
                ]
                self.assertEqual(actual, [1, times[arm]])
            self.assertEqual(
                case["advice"], trial.run.training(trial.run.TRAINING[i][1])
            )
            if name in ("stable", "price", "stock", "denied", "withdraw", "expired"):
                for step in case["steps"][1:]:
                    for view in step["screens"].values():
                        self.assertFalse(view["notify"])
                        self.assertEqual({x[1] for x in view["samples"]}, {"blank"})

    def test_counterexamples_and_reentry(self):
        def outcomes(name):
            arms = self.report["cases"][name]["arms"]
            return tuple(arms[k]["single"] for k in trial.ARMS)

        self.assertEqual(outcomes("am_8"), (0, 0, 1, 1))
        self.assertEqual(outcomes("am_18"), (0, 0, 0, 0))
        self.assertEqual(outcomes("pm_8"), (0, 0, 0, 0))
        self.assertEqual(outcomes("noon_8"), (1, 1, 0, 0))
        self.assertEqual(outcomes("back_noon_18"), (0, 1, 0, 1))
        self.assertEqual(outcomes("empty"), (1, 1, 1, 1))

    def test_wrong_clock_withdrawal_and_relabelled_pixels_fail(self):
        for key in ("clock", "withdraw", "hash", "display", "extra"):
            doc = deepcopy(self.doc)
            first = doc["cases"][0]
            step = first["steps"][1]
            if key == "clock":
                first["advice"]["daily_kst"] = ["18:30"]
            if key == "withdraw":
                doc["cases"][-2]["steps"][-1]["withdraw"]["fixed_current"][1][
                    "through"
                ] = 4
            if key == "hash":
                step["sync"]["learned_history"]["sha256"] = "0" * 64
            if key == "display":
                step["screens"]["fixed_history"]["samples"][1][1] = "SKU0000=99000"
            if key == "extra":
                step["sync"]["fixed_current"] = step["sync"]["learned_current"]
            with self.subTest(key=key), self.assertRaises(ValueError):
                trial.grade(doc)
