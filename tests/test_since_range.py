"""Offline validation only. The loopback replay is a separate explicit operation."""

import unittest
from copy import deepcopy
from unittest.mock import patch

from optional import since_range as trial
from tools.sale_times import Invalid


class SinceRange(unittest.TestCase):
    def setUp(self):
        with (
            patch.object(trial.panel, "load", side_effect=AssertionError),
            patch.object(trial.subprocess, "run", side_effect=AssertionError),
        ):
            self.data = trial.check()

    def test_fixed_calendar_and_body_totals(self):
        data = self.data
        self.assertEqual(
            (data["stores"], data["catalog"], data["registered"]), (100, 3844, 3547)
        )
        plans = data["plans"]
        self.assertEqual(
            [plans[g]["first"] for g in ("1", "3", "7")], [1635, 1452, 820]
        )
        daily = plans["1"]
        self.assertEqual(
            daily["part"],
            {"body": 25924, "request": 1568, "response": 2366, "total": 29858},
        )
        self.assertEqual(daily["whole"]["body"], daily["ignored"]["body"])
        self.assertLess(daily["part"]["total"], daily["common"]["total"])
        self.assertGreater(daily["ignored"]["total"], daily["common"]["total"])

    def test_infrequent_visits_only_use_prefix_on_initial_visit(self):
        for interval in (3, 7):
            records = self.data["days"][::interval]
            plan = self.data["plans"][str(interval)]
            self.assertEqual(plan["visits"], len(records))
            for mode in ("part", "ignored"):
                for key in trial.FIELDS:
                    expected = records[0]["stats"][mode][key] + sum(
                        r["stats"]["whole"][key] for r in records[1:]
                    )
                    self.assertEqual(plan[mode][key], expected)

    def test_invalid_status_size_headers_and_counts(self):
        for mode, field in (
            ("part", "status"),
            ("whole", "body"),
            ("ignored", "request"),
        ):
            bad = deepcopy(self.data)
            bad["days"][0]["stats"][mode][field] += 1
            bad["plans"] = trial.summary(bad["days"])
            with self.assertRaises(Invalid):
                trial.verify(bad)
        for field in ("front", "rest", "day"):
            bad = deepcopy(self.data)
            bad["days"][1][field] += 1
            with self.assertRaises(Invalid):
                trial.verify(bad)
