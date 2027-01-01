"""Offline checks on local HTTP captures and the paired hidden-lag controls."""

import json
import unittest
from copy import deepcopy
from email.utils import parsedate_to_datetime

from optional import mismatch_agent as a


class MismatchAge(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = json.loads(a.REPORT.read_bytes())
        cls.capture = cls.report["capture"]

    def test_replay_and_counts(self):
        self.assertEqual(a.report(self.capture), self.report)
        self.assertEqual(
            self.report["summary"],
            {
                "gets": 316,
                "tool": 152,
                "age_responses": 64,
                "validated": 12,
                "validated_wrong": 6,
            },
        )
        self.assertEqual(
            self.report["equal_pairs"], {"plain": 12, "render": 12, "source": 0}
        )

    def test_age_counterfactuals_and_date(self):
        rows = list(a.cases())
        for i in range(0, 24, 2):
            left, right = rows[i : i + 2]
            self.assertEqual(left["headers"], right["headers"])
            self.assertEqual(left["body"], right["body"])
            self.assertEqual(left["sampled"] - right["sampled"], 600)
            self.assertNotEqual(left["actual"] <= a.CAP, right["actual"] <= a.CAP)
            stamp = parsedate_to_datetime(left["headers"]["date"]).timestamp()
            self.assertEqual(a.NOW - stamp, left["age"] or 0)

    def test_openclaw_does_not_export_age(self):
        for row in self.capture["rows"]:
            self.assertEqual(row["off"], row["default"])
            for location in ("details", "visible"):
                self.assertNotIn("age", row["default"][location])
            self.assertIn("fetchedAt", row["default"]["details"])
            self.assertNotIn("fetchedAt", row["default"]["visible"])

    def test_distinguish_unknown_age_and_data_source(self):
        s = self.report["scores"]
        self.assertEqual(s["zero"]["false"], 1)
        self.assertEqual(s["known"]["held"], 12)
        self.assertEqual(s["missing_ok"]["held"], 8)
        self.assertEqual(s["render"], s["missing_ok"])
        self.assertEqual((s["source"]["lagged_kept"], s["source"]["miss"]), (0, 8))
        self.assertEqual(s["changes_after_sample"]["false"], 1)
        self.assertEqual(s["unchanged_but_old"]["held"], 2)

    def test_detect_tampered_evidence(self):
        for field in ("headers", "truth", "sha", "validation", "gets"):
            c = deepcopy(self.capture)
            c["rows"][0][field] = None
            with self.assertRaises(ValueError):
                a.report(c)
        c = deepcopy(self.capture)
        c["rows"][0]["off"]["visible"].append("age")
        with self.assertRaises(ValueError):
            a.report(c)
