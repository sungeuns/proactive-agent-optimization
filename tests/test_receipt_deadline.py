"""Offline checks of private desktop deadline traces, with no display or bus."""

import json
import unittest
from copy import deepcopy

from optional import receipt_deadline as lab


class ReceiptDeadline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = json.loads(lab.REPORT.read_bytes())

    def test_no_zero_timeout(self):
        self.assertIsNone(lab.delay("ready", True, 100))
        self.assertEqual(lab.delay("timeout", True, 100), 750)
        self.assertEqual(lab.delay("ready_guard", False, 759), 91)
        for t in (-1, 760, 900, 901):
            self.assertIsNone(lab.delay("ready_guard", False, t))

    def test_gap_does_not_hide_measured_overrun(self):
        score = lab.score(
            [[-10, "blank"], [890, "exact"], [900, "exact"], [950, "blank"]]
        )
        self.assertFalse(score["covered"])
        self.assertTrue(score["on_time"])
        self.assertTrue(score["past_end"])
        self.assertEqual(score["max_gap"], 900)

    def test_readiness_race(self):
        lab.verify(self.report)
        for block in self.report["blocks"]:
            rows = {r["policy"]: r for r in block["rows"]}
            lost = rows["lost"]
            both = rows["ready_guard"]
            self.assertIsNone(lost["close"])
            if block["case"] == "through":
                self.assertIsNone(lost["sent"])
                self.assertIsNone(both["sent"])
            elif block["case"] == "early":
                self.assertTrue(both["score"]["on_time"])
            else:
                self.assertEqual(lost["before"][1:], [0, 1])
                self.assertEqual(both["before"][1:], [0, 1])
                self.assertEqual(lost["after"][1:], [0, 1])
                self.assertEqual(both["after"][1:], [0, 0])
                self.assertTrue(lost["score"]["past_end"])
                self.assertFalse(both["score"]["past_end"])

    def test_reject_false_close_or_false_timing(self):
        broken = deepcopy(self.report)
        broken["blocks"][0]["rows"][-1]["close"] = [760, 761]
        with self.assertRaises(ValueError):
            lab.verify(broken)
        broken = deepcopy(self.report)
        broken["blocks"][0]["rows"][0]["score"]["max_gap"] = 0
        with self.assertRaises(ValueError):
            lab.verify(broken)

    def test_reported_late_counts_and_coverage(self):
        table = (lab.REPORT.parents[1] / "research/receipt-deadline.ko.md").read_text()
        rows = [
            line
            for line in table.splitlines()
            if line.startswith("| ") and "/3" in line
        ]
        self.assertEqual(len(rows), len(lab.POLICIES))
        for i, line in enumerate(rows):
            late = []
            for case in lab.RELEASE:
                scores = [
                    b["rows"][i]["score"]
                    for b in self.report["blocks"]
                    if b["case"] == case
                ]
                self.assertTrue(all(s["covered"] for s in scores))
                late.append(sum(s["past_end"] for s in scores))
            self.assertEqual(
                [int(cell.strip()[0]) for cell in line.split("|")[2:5]], late
            )
