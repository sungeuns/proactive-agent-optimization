"""Deadline-aware retries, observer crashes and late second attempts."""

import json
import unittest

from optional import catch_renew_grace as lab
from optional.catch_renew_grace_live import wait_budget


class Grace(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = lab.verified()
        cls.summary = lab.totals(cls.rows)

    def test_replay(self):
        self.assertEqual(len(self.rows), 32)
        for key, expected in {
            "sent": [44, 28, 32, 32],
            "confirmed": [20] * 4,
            "pending": [12] * 4,
            "success": [20, 20, 24, 24],
            "duplicate": [12, 4, 4, 0],
            "miss": [0, 8, 4, 8],
            "any_repeat": [12, 4, 4, 4],
            "partial": [0, 0, 0, 8],
            "clean_with_receipt": [8, 16, 16, 16],
            "kills": [8] * 4,
        }.items():
            self.assertEqual([self.summary[m][key] for m in lab.MODES], expected)
        self.assertEqual(sum(v["frames"] for v in self.summary.values()), 28628)
        for result in self.summary.values():
            self.assertEqual(
                result["unknown"]
                + result["late"]
                + result["wrong"]
                + result["invalid"],
                0,
            )

    def test_planned_boundary_and_final_try(self):
        for mode in ("grace", "withdraw"):
            self.assertEqual(wait_budget(mode, 0, 3149), 0)
            self.assertEqual(wait_budget(mode, 0, 3150), 250)
            self.assertEqual(wait_budget(mode, 1, 3550), 0)
        self.assertEqual(wait_budget("seen", 0, 3550), 0)
        self.assertEqual(wait_budget("arm", 0, 2470), 120)
        self.assertEqual(wait_budget("arm", 1, 3550), 120)

    def test_late_wake_can_reverse_the_choice(self):
        for row in self.rows:
            lane = row["by"]
            current = lane["grace"]
            if row["scene"] in ("edge", "blind"):
                self.assertEqual(
                    (
                        current["success"],
                        current["confirmed"],
                        lane["seen"]["duplicate"],
                    ),
                    (1, 1, 1),
                )
            if row["scene"] == "short":
                self.assertEqual(
                    (current["success"], current["pending"], lane["arm"]["miss"]),
                    (1, 1, 1),
                )
            if row["scene"] == "drift":
                self.assertEqual((current["miss"], lane["seen"]["success"]), (1, 1))
            if row["scene"] == "slow":
                self.assertLess(current["first"], 500)
                self.assertGreater(lane["arm"]["first"], 1900)

    def test_observer_exit_is_not_automatically_safe_to_withdraw(self):
        for r in self.rows:
            if r["scene"] not in ("crash", "crash_drift"):
                continue
            first = r["by"]["withdraw"]
            self.assertEqual(first["withdrawn"], 1)
            self.assertEqual(first["partial"], 1)
            a, b = first["segments"][0]
            self.assertEqual(a, b)
            if r["scene"] == "crash":
                self.assertEqual(
                    (first["success"], first["any_repeat"], first["duplicate"]),
                    (1, 1, 0),
                )
            else:
                self.assertEqual((first["miss"], r["by"]["grace"]["success"]), (1, 1))

    def test_duration_changes_the_ranking(self):
        with self.assertRaises(ValueError):
            lab.sensitivity(self.rows, True)
        for threshold, one, clean in (
            (1000, [20, 20, 24, 24], [20, 20, 24, 20]),
            (1100, [21, 16, 20, 22], [20, 16, 20, 18]),
            (1200, [24, 16, 16, 16], [20, 16, 16, 12]),
        ):
            outcome = lab.sensitivity(self.rows, threshold)
            self.assertEqual([outcome[m]["one"] for m in lab.MODES], one)
            self.assertEqual([outcome[m]["only_one_visible"] for m in lab.MODES], clean)
            for row in outcome.values():
                self.assertEqual(
                    row["one"] + row["none"] + row["several"] + row["excluded"], 32
                )

    def test_mutation_is_rejected_by_independent_audit(self):
        for bad in (
            "early",
            "response",
            "order",
            "pending",
            "cut",
            "clock",
            "late",
            "origin",
        ):
            record = json.loads(lab.OUT.read_bytes())
            first = {
                r["scene"]: r["by"] for r in record["main"]["cases"] if r["turn"] == 0
            }
            if bad == "early":
                first["crash"]["withdraw"]["steps"][0]["exit_seen"] = 0
            if bad == "response":
                first["slow"]["grace"]["steps"][0]["reply"][3] = False
            if bad == "order":
                record["main"]["cases"].reverse()
            if bad == "pending":
                first["drift"]["grace"]["pending"] = None
            if bad == "cut":
                first["short"]["grace"]["steps"][0]["closed"] = 2000
            if bad == "clock":
                first["normal"]["grace"]["steps"][0]["observer"]["samples"][-1] += 100
            if bad == "late":
                first["crash_drift"]["withdraw"]["steps"][1]["start"] = 1900
            if bad == "origin":
                record["inputs"].clear()
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                lab.audit(record)
