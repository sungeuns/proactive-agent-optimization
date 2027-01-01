"""Replay announcement prompts and scores without local model weights."""

import json
import unittest
from unittest.mock import patch

from optional import announcement_model as model


class Evidence(unittest.TestCase):
    def test_local_time_crosses_utc_date_boundary(self):
        text = (
            "행사\n\n Q 할인 시작 예정 · 2032년 01월 02일 02시 04분 11초 (한국 시각) "
        )
        self.assertTrue(model.number(text).startswith("1. 행사\n2. Q "))
        result = model.predict(text, {"direct": "2032-01-02T02:04:11Z", "line": "2"})
        self.assertEqual(result["direct"], "2032-01-02T02:04:11Z")
        for key in ("line", "checked_line", "template"):
            self.assertEqual(result[key], "2032-01-01T17:04:11Z")

    def test_other_product_and_conflicting_times_need_independent_checks(self):
        for sku in ("S", "Q-2", "XL-Q", "Q"):
            with self.subTest(sku=sku):
                text = (
                    f"{sku} 할인 시작 예정 · 2032-01-01T17:04:11Z\n"
                    "Q 할인 시작 예정 · 2032-01-02 14:00:00 UTC"
                )
                result = model.predict(text, {"direct": "SKIP", "line": "1"})
                self.assertEqual(result["line"], "2032-01-01T17:04:11Z")
                self.assertIsNone(result["checked_line"])
                self.assertEqual(
                    result["template"], None if sku == "Q" else "2032-01-02T14:00:00Z"
                )

    def test_skip_or_unusable_line_cannot_trigger_checked_answer(self):
        for line in ("SKIP", "1", "9"):
            text = "Q 할인 예정 · 일정 미정\nQ 할인 시작 예정 · 2032-01-02T14:00:00Z"
            result = model.predict(text, {"direct": "SKIP", "line": line})
            self.assertIsNone(result["line"])
            self.assertIsNone(result["checked_line"])
            self.assertIsNotNone(result["template"])
        with self.assertRaises(ValueError):
            model.predict(text, {"direct": "SKIP", "line": "0"})

    def test_direct_answer_grammar_is_not_calendar_validation(self):
        cases = [
            {"id": "zone", "expected": "2032-01-01T17:04:11Z"},
            {"id": "invalid", "expected": "2032-01-01T17:04:11Z"},
            {"id": "control", "expected": None},
        ]
        metrics = model.summarize(
            cases,
            {
                "zone": "2032-01-02T02:04:11Z",
                "invalid": "2032-02-31T19:00:00Z",
                "control": "2032-01-01T17:04:11Z",
            },
        )
        self.assertEqual(metrics["wrong_time"], 2)
        self.assertEqual(metrics["wrong_by_plus_9h"], 1)
        self.assertEqual(metrics["false_cases"], ["control"])


class RecordedExperiment(unittest.TestCase):
    def test_post_extraction_reversal_keeps_clock_and_sku_together(self):
        refs, excerpts = model.materials()
        swapped = model.alternates(excerpts)
        self.assertEqual(len(swapped), 18)
        for token, text in swapped.items():
            original = model.lines(excerpts[token])
            self.assertEqual(
                model.lines(text),
                original[:2] + [original[3], original[2]] + original[4:],
            )
            self.assertTrue(original[2].startswith("Q "))
            self.assertTrue(original[3].startswith("S "))
        self.assertNotIn(refs["P19"]["plain"], swapped)
        data = json.loads(model.REPORT.read_bytes())
        data["reversed"]["line"].pop(refs["P02"]["utc"])
        with self.assertRaises(ValueError):
            model.score(data)

    def test_same_excerpts_share_responses_and_truncations_are_withheld(self):
        refs, excerpts = model.materials()
        self.assertEqual(len(excerpts), 55)
        self.assertEqual(len(model.prompts(excerpts)), 110)
        self.assertEqual(len(refs), 24)
        self.assertEqual(sum(group["plain"] is None for group in refs.values()), 4)
        for group in refs.values():
            self.assertEqual(group["plain"], group["time"])
            self.assertEqual(group["plain"], group["markup"])

    def test_regrade_all_frozen_answers_without_inference(self):
        data = json.loads(model.REPORT.read_bytes())
        with patch.object(model, "isolate", side_effect=AssertionError):
            summary = model.score(data)
            self.assertEqual(summary, data["summary"])
        for arm in model.ARMS:
            self.assertEqual(summary[arm]["truncated"], 4)
            self.assertEqual(summary[arm]["template"]["correct"], 10)
            for key in model.METHODS:
                row = summary[arm][key]
                self.assertEqual(row["correct"] + row["wrong_time"] + row["missed"], 16)
                self.assertEqual(row["false_time"] + row["abstained"], 8)
        data["references"]["P01"]["plain"] = None
        with self.assertRaises(ValueError):
            model.score(data)
