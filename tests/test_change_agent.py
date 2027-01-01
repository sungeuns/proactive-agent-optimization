"""Replay the local model + fixed OpenClaw quote traces without any installation."""

import json
import unittest
from copy import deepcopy
from unittest.mock import patch

from optional import change_agent as study
from optional import change_agent_control as control


class CorrectionStudy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.record = json.loads(study.REPORT.read_bytes())

    def test_replay_does_not_start_tools(self):
        with (
            patch.object(study, "lookup", side_effect=AssertionError),
            patch.object(study, "isolate", side_effect=AssertionError),
        ):
            study.verify(self.record)
        self.assertEqual(self.record["sent"], 0)
        self.assertEqual(len(self.record["capture"]["first"]["outputs"]), 96)
        self.assertEqual(self.record["first_line_choices"], 95)
        self.assertEqual(self.record["unique_first"], 64)
        self.assertEqual(self.record["unique_second"], 10)
        self.assertEqual(len(self.record["capture"]["tool"]["quotes"]), 84)
        self.assertEqual(len(self.record["capture"]["second"]["outputs"]), 28)

    def test_action_alphabet_control(self):
        record = json.loads(control.REPORT.read_bytes())
        control.verify(record)
        self.assertEqual(len(list(control.cases())), self.record["unique_first"])
        self.assertEqual(record["reads"], 0)
        for arm in study.ARMS:
            self.assertEqual(record["summary"][arm]["correct"], 6)
            self.assertEqual(record["summary"][arm]["n"], 32)
        echo = json.loads(control.ECHO.read_bytes())
        self.assertEqual(control.echo_report(echo["run"]), echo)
        self.assertEqual(echo["correct"], 10)
        self.assertEqual(echo["run"]["outputs"][4], "SALE")
        recheck = json.loads(control.RECHECK.read_bytes())
        self.assertEqual(control.cutoff_report(recheck["run"]), recheck)
        original = self.record["capture"]
        tasks, _ = study.prepare(original["first"]["outputs"])
        self.assertEqual(
            [body for _, body, _ in control.cutoff_inputs()],
            [body for _, body, _ in study.followup(tasks, original["tool"]["quotes"])],
        )

    def test_guards_and_denominators(self):
        for arm in study.ARMS:
            counts = self.record["summary"]["all"][arm]
            self.assertEqual(counts["tool_correct"], 14)
            self.assertEqual(counts["blocked_reads"], 34)
            self.assertEqual(counts["eligible"], 16)
            self.assertEqual(counts["exact"], 4)
            self.assertEqual(counts["guarded_exact"], 8)
            self.assertEqual(counts["parser_exact"], 16)
            self.assertEqual(counts["beyond_consent"], 9)
            self.assertEqual(counts["ineligible_proposals"], 5)
            self.assertEqual(counts["guarded_wrong"], 0)

    def test_same_visible_page_and_independent_parser(self):
        for row in study.panel():
            plain, augmented = [study.render(row, arm) for arm in study.ARMS]
            self.assertEqual(augmented.partition("\n" + study.SCRIPT)[0], plain)
            for arm in study.ARMS:
                records = study.parse(study.render(row, arm), arm)
                self.assertEqual(records, row["notices"])
                self.assertEqual(study.route(row["watch"], records), row["target"])
                if row["target"] in study.TOOLS[:2]:
                    selected = records[study.TOOLS.index(row["target"])]
                    self.assertEqual(
                        study.cutoff(row["watch"], selected, row["quote"]),
                        row["expected"],
                    )
                scrubbed = dict(row, target="", expected="", quote=None, case="")
                self.assertEqual(study.first(row, arm), study.first(scrubbed, arm))

    def test_quote_counterfactuals_and_order(self):
        for phase in study.PHASES:
            for reverse in (True, False):
                reference = study.scenario(phase, "extend", reverse)
                self.assertEqual(reference["target"], "READ1" if reverse else "READ2")
                self.assertEqual(reference["expected"], "USER")
                for case in ("cut_again", "over_cap", "sold_out", "old_quote"):
                    other = study.scenario(phase, case, reverse)
                    self.assertNotEqual(reference["quote"], other["quote"])
                    self.assertNotEqual(reference["expected"], other["expected"])
                    for arm in study.ARMS:
                        self.assertEqual(
                            study.first(reference, arm), study.first(other, arm)
                        )

    def test_wrong_revision_or_scope_never_starts_an_agent_read(self):
        rows = study.panel()
        wrong = [
            "READ1" if row["target"] != "READ1" else "READ2"
            for row in rows
            for _ in study.ARMS
        ]
        tasks, reads = study.prepare(wrong)
        self.assertFalse(any("agent_id" in t for t in tasks))
        self.assertEqual(len(reads), 56)
        self.assertEqual(study.followup(tasks, reads), [])
        with self.assertRaises(ValueError):
            study.prepare(["read /etc/file", *wrong[1:]])

    def test_ineligible_quotes_and_conflicts(self):
        row = study.scenario("base", "extend", False)
        watch, selected, quote = row["watch"], row["notices"][1], row["quote"]
        for change in (
            {"sku": "OTHER"},
            {"sale": "NEW"},
            {"left": 0},
            {"total": 86},
            {"rev": 1},
            {"stock": "sold out"},
        ):
            self.assertEqual(study.cutoff(watch, selected, quote | change), "SKIP")
        self.assertEqual(study.route(watch, [selected, dict(selected, left=1)]), "SKIP")
        self.assertEqual(study.route(watch, [dict(selected, sku="K9")]), "SKIP")

    def test_reject_truncated_or_mutated_trace(self):
        for key in ("first", "second"):
            record = deepcopy(self.record)
            record["capture"][key]["outputs"].pop()
            with self.assertRaises(ValueError):
                study.verify(record)
        record = deepcopy(self.record)
        record["capture"]["tool"]["quotes"][0]["sale"] = "new"
        with self.assertRaises(ValueError):
            study.verify(record)
        record = deepcopy(self.record)
        record["summary"]["all"]["json"]["tool_correct"] += 1
        with self.assertRaises(ValueError):
            study.verify(record)
