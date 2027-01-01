"""Verify paired outcomes, seller inputs, replays and isolated pixel evidence offline."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from optional import lantern_latch_pulse_gap_window_overlap_run_shop as audit

run = audit.run
SKU, PEER = audit.SKU, audit.PEER
EXPECTED = {
    "html_opening": {"direct"},
    "json_opening": {"direct"},
    "run_opening": {"direct", "hidden"},
    "html_waiting": {"direct", "waiting"},
    "json_waiting": {"direct", "waiting"},
    "run_waiting": {"direct", "hidden", "waiting", "both"},
}


class Trial(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with (
            patch.object(run, "measure", side_effect=AssertionError),
            patch.object(run.client, "handle", side_effect=AssertionError),
            patch.object(run.client, "publish", side_effect=AssertionError),
        ):
            cls.doc = audit.read()
            cls.result = audit.grade(cls.doc)
        cls.rows = {r["case"]: r for r in cls.doc["cases"]}

    def test_timing_and_guard_denominators(self):
        self.assertEqual(
            (self.result["carts"], self.result["reads"], self.result["panels"]),
            (140, 30, 12),
        )
        self.assertEqual(self.doc["before"], self.doc["after"])
        self.assertEqual(self.doc["after"]["orders"], 0)
        for arm, want in EXPECTED.items():
            with self.subTest(arm=arm):
                data = self.result["methods"][arm]
                self.assertEqual(
                    (data["crossings"], data["eligible"], data["observable"]), (8, 5, 4)
                )
                self.assertEqual(data["timely"], len(want))
                self.assertEqual(data["ticket"], len(want) + 3)
                self.assertEqual(data["shown"], len(want))
                self.assertLessEqual(data["gap_ms"], 100)
                self.assertEqual(data["unwanted"], 0)
                for case, states in self.result["cases"].items():
                    event = states[arm]
                    self.assertEqual(event["timely"], case in want)
                    if case in want:
                        self.assertEqual(event["status"], "ready")
                        self.assertGreaterEqual(event["ms"], 3000)
                        self.assertGreater(event["margin_ms"], 0)
                    else:
                        self.assertEqual(event["ms"], 0)
                        self.assertEqual(
                            event["status"],
                            {
                                "shipping": "cart",
                                "withdrawn": "withdrawn",
                                "late": "late",
                            }.get(case, "empty"),
                        )

    def test_saved_documents_match_client_reopen(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name, row in self.rows.items():
                for i in (1, 2, 4):
                    visit = row["steps"][i]["visit"]
                    at = row["steps"][i]["edit"][1]["at"] // 1000
                    for arm, (mode, _) in run.ARMS.items():
                        expected = visit["readers"][arm][1]
                        self.assertNotEqual(expected["repeat"]["status"], "review")
                        body = visit["public"][1][mode]
                        path = Path(tmp).resolve() / f"{name}-{arm}.db"
                        self.assertEqual(
                            run.local(
                                path, body, at, row["users"][arm] if i == 1 else None
                            ),
                            expected,
                        )
                        self.assertEqual(path.stat().st_mode & 0o077, 0)

    def test_missing_prices_break_older_evidence(self):
        both = self.rows["both"]["steps"]
        initial = both[1]["visit"]
        self.assertEqual(
            initial["readers"]["run_opening"][1]["first"]["status"], "missed"
        )
        self.assertEqual(
            initial["readers"]["run_waiting"][1]["first"]["status"], "waiting"
        )
        self.assertNotIn(SKU, initial["public"][1]["run"])
        second = both[2]["visit"]
        self.assertEqual(dict(json.loads(second["public"][1]["run"])[-1])[SKU], [99000])
        expected = both[3]["edit"][1]["at"] // 1000
        final = both[4]["visit"]
        self.assertEqual(
            final["readers"]["run_waiting"][1]["ticket"]["over_at"], expected
        )
        self.assertEqual(
            dict(json.loads(final["public"][1]["run"])[-1])[SKU], [99000, 101000, 99000]
        )
        for body in self.rows["missing"]["steps"][4]["visit"]["public"][1].values():
            self.assertNotIn(SKU, body)
            self.assertIn(PEER, body)

    def test_reject_mutations_even_without_result_pin(self):
        visit = self.rows["direct"]["steps"][-1]["visit"]
        changes = [
            (
                visit["public"][1],
                "html",
                visit["public"][1]["html"].replace("99,000", "98,000"),
            ),
            (visit["public"][1], "json", visit["public"][1]["json"] + " "),
            (
                visit["public"][1],
                "run",
                visit["public"][1]["run"].replace("120000", "101000"),
            ),
            (visit["readers"]["json_waiting"][1]["repeat"], "status", "review"),
            (visit["readers"]["run_waiting"][1]["ticket"], "over_at", 1),
            (visit["carts"][SKU][1], "fee", 4100),
            (visit, "consent", False),
            (visit["decisions"]["run_waiting"], "key", PEER + "=99000"),
            (visit, "firm", visit["issued"] + 4999),
            (self.rows["direct"]["users"]["run_opening"], "wait", True),
        ]
        for obj, key, value in changes:
            with (
                self.subTest(key=key),
                patch.dict(obj, {key: value}),
                self.assertRaises(ValueError),
            ):
                audit.grade(self.doc)

    def test_reject_wrong_pixels_and_interrupted_coverage(self):
        samples = self.rows["direct"]["screens"]["html_opening"]["samples"]
        found = next(
            i for i, (_, color, _) in enumerate(samples) if color == SKU + "=99000"
        )
        for label in (PEER + "=99000", "blank"):
            previous = samples[found + 2][1]
            try:
                samples[found + 2][1] = label
                with self.assertRaises(ValueError):
                    audit.grade(self.doc)
            finally:
                samples[found + 2][1] = previous
        old = samples[found + 1][2]
        try:
            samples[found + 1][2] = samples[found][0] + 101
            with self.assertRaises(ValueError):
                audit.grade(self.doc)
        finally:
            samples[found + 1][2] = old
