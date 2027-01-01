"""Independent checks of matched Swift costs, time origins and counterfactual gates."""

import json
import unittest
from copy import deepcopy

from optional import swift_pairs as study


class Pairs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = study.report()
        cls.groups = cls.report["groups"]

    def test_static_report_and_distinct_trials(self):
        self.assertEqual(self.report, json.loads(study.RESULT.read_bytes()))
        names = [name for group in self.groups.values() for name in group["cases"]]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(len(names), 19)
        self.assertEqual(len(self.report["primary_eligible"]["cases"]), 12)
        for group in self.groups.values():
            for row in group["pairs"].values():
                self.assertEqual(
                    sum(
                        row[k] for k in ("both", "batch_only", "serial_only", "neither")
                    ),
                    len(group["cases"]),
                )
                if row["both"]:
                    self.assertEqual(row["after_signal_first_ms"]["n"], row["both"])
                else:
                    self.assertIsNone(row["after_signal_first_ms"])
            for gate in group["gate"].values():
                self.assertEqual(gate["carts"], group["eligible"])
                previous = 0
                for factor in study.QUARTERS:
                    result = gate["factors"][factor]
                    self.assertTrue(previous <= result["skipped"] <= gate["carts"])
                    self.assertEqual(
                        result["lost"] + result["skipped_misses"], result["skipped"]
                    )
                    self.assertLessEqual(result["lost"], gate["valid"])
                    previous = result["skipped"]

    def test_equal_estimate_proceeds_and_shorter_budget_blocks(self):
        for factor, q in study.QUARTERS.items():
            for calls in (2, 3):
                estimate = 25 * calls * q
                self.assertFalse(study.skip(100, estimate, calls, factor))
                self.assertTrue(study.skip(100, estimate - 1, calls, factor))
        self.assertTrue(study.skip(1, -1, 2, "0.5"))

    def test_signal_deadline_not_future_cart_time(self):
        row = study.repeat.record("swap2")
        case = study.repeat.verify("swap2", row)
        sample = study.sample(row, case, "batch")
        self.assertEqual(
            (sample["public_ms"], sample["left_ms"], sample["calls"]), (288, 565, 2)
        )
        self.assertTrue(sample["hit"] and sample["skip"]["1"])
        delayed = deepcopy(row)
        delayed["lanes"]["batch"]["checks"][-1]["checked"] += 9000
        missed = deepcopy(case)
        missed["methods"]["batch"]["hit"] = False
        self.assertEqual(study.sample(delayed, missed, "batch")["skip"], sample["skip"])
        delayed["ops"][0]["capture"][0]["event"]["end"] += 1
        with self.assertRaises(ValueError):
            study.sample(delayed, missed, "batch")

    def test_paired_differences_not_differences_of_medians(self):
        primary = self.report["primary_eligible"]["pairs"]
        for key, finish, display in (("html", -264, -87), ("api", -266.5, -61)):
            row = primary[key]
            self.assertEqual(row["after_signal_checked_ms"]["delta"], finish)
            self.assertEqual(row["after_signal_first_ms"]["delta"], display)
            self.assertEqual(row["after_signal_first_ms"]["n"], 5)
            self.assertEqual(row["cost_delta"]["bytes"], 811)
            self.assertEqual(row["cost_delta"]["callbacks"], 1)
            self.assertEqual(row["cost_delta"]["sql"], -52)
            self.assertEqual(row["cost_delta"]["http"], -1)
            self.assertEqual(self.groups["rotation"]["pairs"][key]["batch_only"], 4)
            self.assertIsNone(
                self.groups["controls"]["pairs"][key]["after_signal_checked_ms"]
            )
        base = self.groups["base"]["pairs"]["html"]["after_signal_checked_ms"]
        self.assertNotEqual(base["delta"], base["batch"] - base["serial"])

    def test_skipped_cart_can_destroy_a_valid_display(self):
        boundary = self.groups["boundary"]["gate"]
        repeat = self.groups["rotation"]["gate"]
        for mode, skips in (("html", 7), ("api", 7), ("htmlbatch", 4), ("batch", 4)):
            cell = boundary[mode]["factors"]["1"]
            self.assertEqual((cell["skipped"], cell["lost"]), (skips, 0))
        self.assertEqual(repeat["batch"]["factors"]["1"]["lost"], 1)
        self.assertEqual(repeat["htmlbatch"]["factors"]["1"]["lost"], 0)
        for mode in ("batch", "htmlbatch"):
            self.assertEqual(repeat[mode]["factors"]["1.25"]["lost"], 4)
