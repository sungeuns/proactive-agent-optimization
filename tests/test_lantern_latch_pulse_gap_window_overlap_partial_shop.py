"""Replay the frozen checkout decisions and isolate the single missing row."""

import json
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from optional import lantern_latch_pulse_gap_window_overlap_partial_shop as trial


class PartialCheckout(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        doc = trial.audit.read()
        cases, answers, _ = trial.kit.vectors(doc, trial.audit.grade(doc))
        index = next(i for i, r in enumerate(doc["cases"]) if r["case"] == "lower")
        cls.case = cases[index]
        cls.expected = answers[index][-1]
        cls.logs = [
            step["visit"]["readers"][trial.kit.ARM][1]["log"]
            for step in doc["cases"][index]["steps"]
            if "visit" in step
        ]

    def test_complete_controls_and_frozen_gate_decisions(self):
        with (
            patch.object(trial.audit.run, "measure", side_effect=AssertionError),
            patch.object(trial.audit.run, "publish", side_effect=AssertionError),
            patch.object(trial.audit.run, "run_cli", side_effect=AssertionError),
        ):
            facts = trial.verify()
        self.assertEqual(
            facts,
            {
                "source_sha256": trial.audit.PIN,
                "cases": 12,
                "decisions": 24,
                "complete_matches": 24,
                "strict_held": 24,
                "partial_matches": 24,
                "reviews": 21,
                "again": 0,
                "primary_missing": 24,
                "peer_reviews": 1,
                "gate": {
                    "ready": 15,
                    "cart": 3,
                    "empty": 3,
                    "withdrawn": 1,
                    "stale": 1,
                    "late": 1,
                },
                "sent": False,
            },
        )

    def replay(self, logs):
        with TemporaryDirectory() as tmp:
            return trial.replay(
                trial.partial,
                Path(tmp).resolve() / "pair",
                self.case["config"],
                self.case["visits"],
                logs,
                trial.PEER,
            )

    def test_removes_only_the_peer_on_the_last_visit_including_retries(self):
        with patch.object(
            trial.partial, "handle", wraps=trial.partial.handle
        ) as handle:
            replies = self.replay(self.logs)
        opening, *calls = handle.call_args_list
        visits = self.case["visits"]
        self.assertEqual(opening.args[4], visits[0]["packet"].encode())
        self.assertEqual(set(opening.args[5]), set(trial.audit.SKUS))
        for index, visit in enumerate(visits[1:]):
            recorded = json.loads(visit["packet"])
            if index == 2:
                self.assertEqual(recorded[-1].pop()[0], trial.PEER)
            for call in calls[5 * index : 5 * index + 5]:
                if call.args[1] == "sync":
                    self.assertEqual(json.loads(call.args[4]), recorded)
        self.assertEqual(replies[1][trial.PEER], trial.audit.result("missing"))
        self.assertEqual(replies[1][trial.PRIMARY]["status"], "review")
        self.assertEqual(replies[3][trial.PRIMARY], trial.audit.result("empty"))

    def test_detects_forged_receipts_before_gate_comparison(self):
        for field, value in (("over_at", 1), ("sent", True), ("may_display", 0)):
            logs = deepcopy(self.logs)
            logs[-1][1][1][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.replay(logs)

    def test_rechecks_quote_consent_deadline_and_repeat(self):
        replies = self.replay(self.logs)
        check = self.case["visits"][-1]["check"]
        self.assertEqual(
            trial.decision(replies, check, self.expected)["status"], "ready"
        )
        for change in (
            {"quote": check["quote"] | {"fee": 6000}},
            {"consent": False},
            {"firm": check["now"] + 100},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                trial.decision(replies, check | change, self.expected)
        replies[3] = replies[1]
        with self.assertRaises(ValueError):
            trial.decision(replies, check, self.expected)
