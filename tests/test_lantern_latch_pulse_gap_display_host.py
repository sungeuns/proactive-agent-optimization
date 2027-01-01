"""Read the pinned isolated run without starting a process or requiring OpenClaw."""

import unittest
from copy import deepcopy
from unittest.mock import patch

from optional import lantern_latch_pulse_gap_display_host as study


class DisplayHost(unittest.TestCase):
    def test_strict_aggregate_only_no_host_or_workspace_dependency(self):
        with (
            patch.object(study.host, "_sandbox", side_effect=AssertionError),
            patch.object(study.subprocess, "run", side_effect=AssertionError),
        ):
            doc = study.read()
        self.assertEqual(doc["command_count"], 7)
        self.assertEqual(doc["host"]["tool"], "exec")
        self.assertEqual(doc["host"]["interfaces"], ["lo"])
        self.assertEqual(doc["host"]["model_calls"], 0)
        self.assertFalse(doc["host"]["live_gateway"])
        self.assertTrue(doc["source_unchanged"])
        for k in ("scheduled", "sent", "may_display"):
            self.assertIs(doc[k], False)
        for token in (
            b"BOOK",
            b"MUG",
            b"TEA",
            b"95000",
            b"93000",
            b"120000",
            b"from_ms",
            b"/tmp",
            b".csv",
            b"workspace",
        ):
            self.assertNotIn(token, study.canonical(doc))

    def test_repeated_results_and_missingness_bounds(self):
        rows = study.read()["rows"]
        self.assertEqual(
            [r["stage"] for r in rows],
            [
                "sample",
                "retry",
                "missing_coverage",
                "missing_visible",
                "bad_count",
                "bad_order",
                "restore",
            ],
        )
        for row in rows:
            if row["stage"] in ("bad_count", "bad_order"):
                self.assertEqual((row["status"], row["code"]), ("hold", 2))
                self.assertNotIn("bounds", row)
                continue
            self.assertEqual(row["episodes"], 6)
            self.assertEqual(row["A"], [1, 3, 2])
            self.assertEqual((row["status"], row["code"]), ("graded", 0))
            b = {"missing_coverage": [0, 2, 4], "missing_visible": [0, 5, 1]}.get(
                row["stage"], [3, 2, 1]
            )
            self.assertEqual(row["B"], b)
            self.assertEqual(row["bounds"], [b[0] - 3, b[0] + b[2] - 1])

    def test_reject_edited_outputs_origins_or_excess_payload(self):
        doc = study.read()
        for key in ("grader", "worker", "plan", "sandbox"):
            with self.subTest(k=key), self.assertRaises(ValueError):
                study.check(doc | {"sources": doc["sources"] | {key: "0" * 64}})
        for k, value in (
            ("host", doc["host"] | {"model_calls": 1}),
            ("fixture", "0" * 64),
            ("sent", True),
            ("source_unchanged", False),
            ("trace", "private"),
        ):
            with self.subTest(k=k), self.assertRaises(ValueError):
                study.check(doc | {k: value})
        for i, change in enumerate(
            (
                {"A": [True, 3, 2]},
                {"file": "prices.csv"},
                {"B": [0, 5, 1]},
                {"bounds": [-3, 3]},
                {"code": 0},
                {"episodes": 6},
                {"status": "hold"},
            )
        ):
            bad = deepcopy(doc)
            bad["rows"][i].update(change)
            with self.subTest(index=i), self.assertRaises(ValueError):
                study.check(bad)
