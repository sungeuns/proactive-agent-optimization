"""Dunst history replay checks. No real notification backend is invoked."""

import json
import unittest
from copy import deepcopy

from optional import resume_history as lab


class ResumeHistory(unittest.TestCase):
    def test_all_fields_must_belong_to_one_record(self):
        entry = {"appname": "A", "summary": "S", "body": "B", "stack_tag": "n"}

        def inspect(entries):
            return lab.decide(entries, "A", "S", "B", "n", 0, 0)

        self.assertEqual(inspect([entry])["action"], "suppress")
        for field in entry:
            self.assertEqual(inspect([entry | {field: "other"}])["action"], "retry")
        self.assertEqual(
            inspect([entry | {"body": "other"}, entry | {"stack_tag": "other"}])[
                "exact"
            ],
            0,
        )

    def test_occupancy_only_defers(self):
        for active, queued in ((1, 0), (0, 1)):
            result = lab.decide([], "A", "S", "B", "n", active, queued)
            self.assertEqual(result["action"], "defer")
            self.assertEqual(result["exact"], 0)

    def test_counterexamples(self):
        data = json.loads(lab.REPORT.read_bytes())
        lab.verify(data)
        for row in data["trials"]:
            case = row["case"]
            record = row["recovery"]
            score = row["score"]
            if case in ("expired", "limit_zero", "removed"):
                self.assertEqual(record["exact"], 1)
                self.assertEqual(score["episodes"], 0 if case == "removed" else 1)
            if case in ("cleared", "evicted", "disabled"):
                self.assertEqual(record["action"], "retry")
                self.assertEqual(score["episodes"], 2)
            if case in ("queued", "active"):
                self.assertEqual(record["action"], "defer")
                self.assertEqual(record["records"], 0)
                self.assertEqual(score["episodes"], 1)
            if case in ("other_tag", "other_body", "absent"):
                self.assertEqual(record["exact"], 0)
                self.assertFalse(score["seen_before"])
                self.assertTrue(score["seen_after"])

    def test_invalid_measurement(self):
        report = json.loads(lab.REPORT.read_bytes())
        for key, val in (("action", "retry"), ("exact", 0)):
            broken = deepcopy(report)
            broken["trials"][0]["recovery"][key] = val
            with self.assertRaises(ValueError):
                lab.verify(broken)

    def test_observer_controlled_ambiguity(self):
        records = json.loads(lab.REPORT.read_bytes())["trials"]
        for row in records:
            self.assertTrue(row["score"]["covered"])
            if row["case"] == "removed":
                self.assertEqual(row["control"][1:], [0, 1, 0])
                self.assertEqual(row["recovery"]["records"], 1)
            if row["case"] == "cleared":
                self.assertEqual(row["control"][1:], [0, 0, 1])
                self.assertEqual(row["recovery"]["records"], 0)
            if row["case"] in ("evicted", "other_tag"):
                self.assertEqual(row["recovery"]["same_terms"], 1)
                self.assertEqual(row["recovery"]["same_tag"], 0)
            if row["case"] == "other_body":
                self.assertEqual(row["recovery"]["same_terms"], 0)
                self.assertEqual(row["recovery"]["same_tag"], 1)
