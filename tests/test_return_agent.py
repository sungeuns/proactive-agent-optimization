"""Replay all OpenClaw cold-start, raw-card and indexed-read captures offline."""

import json
import unittest
from copy import deepcopy
from unittest.mock import patch

from optional import return_agent as trial
from optional import return_agent_card as cards
from optional import return_agent_index as index


class ReturnAgent(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.record = json.loads(trial.REPORT.read_bytes())
        cls.cards = json.loads(cards.REPORT.read_bytes())
        cls.index = json.loads(index.REPORT.read_bytes())

    def test_no_live_dependency_or_reuse_of_one_worker(self):
        with patch.object(
            trial, "measure", side_effect=AssertionError("No installed host expected")
        ):
            trial.verify(self.record)
            cards.verify(self.cards)
            index.verify(self.index)
        self.assertEqual(len({r["pid"] for r in self.record["capture"]["rounds"]}), 3)
        for name, value in {
            "jobs": 336,
            "fetches": 72,
            "bootstraps": 672,
            "explicit_reads": 96,
            "sent": 0,
        }.items():
            self.assertEqual(self.record[name], value)

    def test_strong_html_baseline_and_matched_bytes(self):
        inputs = trial.inputs()
        for phase, run in enumerate(self.record["capture"]["rounds"]):
            for i in range(0, len(run["fetched"]), 3):
                plain, embedded, data = run["fetched"][i : i + 3]
                self.assertEqual(plain, embedded)
                self.assertEqual(json.loads(data["text"]), plain["parsed"])
                page = inputs["rounds"][phase]["pages"][i + 1]["page"]
                block = (
                    '<script type="application/json">'
                    + trial.compact(data["parsed"])
                    + "</script>"
                )
                self.assertIn(block, page)
                self.assertEqual(
                    page.replace(block, ""), inputs["rounds"][phase]["pages"][i]["page"]
                )
        self.assertEqual(
            self.record["summary"]["html"], self.record["summary"]["embedded"]
        )
        self.assertEqual(self.record["summary"]["html"], self.record["summary"]["data"])

    def test_memory_absence_and_duplicate_after_trimming(self):
        main = self.record["summary"]["html"]["main"]
        cron = self.record["summary"]["html"]["cron"]
        for layout in ("head", "short", "tail", "record"):
            self.assertEqual(main[layout]["exact"], 4)
        self.assertEqual(main["middle"]["missed"], 4)
        self.assertEqual(main["append"]["duplicates"], 2)
        self.assertEqual(main["append"]["exact"], 2)
        self.assertEqual(main["strict"]["missed"], 4)
        self.assertEqual(main["strict"]["duplicates"], 0)
        for layout in trial.LAYOUTS:
            self.assertEqual(cron[layout]["exact"], 4 if layout == "record" else 0)
            self.assertEqual(
                cron[layout]["missing_state"], 0 if layout == "record" else 16
            )
            self.assertEqual(cron[layout]["ineligible"], 0)

    def test_retained_approval_and_latest_record_are_distinct(self):
        records = self.record["capture"]["rounds"][2]["records"]
        self.assertEqual(
            records[trial.LAYOUTS.index("append")], [19999, True, 1, False, "pick"]
        )
        self.assertEqual(
            records[trial.LAYOUTS.index("record")], [0, False, 2, True, "done"]
        )
        self.assertEqual(
            records[trial.LAYOUTS.index("middle")], [19999, True, None, None, "missing"]
        )

    def test_boundary_timing_and_stale_sale(self):
        inputs = trial.inputs()
        for case_index, expected in enumerate(
            (
                ("pick", "done"),
                ("pick", "done"),
                ("hold", "pick"),
                ("hold", "pick"),
                ("hold", "old"),
                ("different", "different"),
                ("hold", "hold"),
                ("different", "different"),
            )
        ):
            i = next(
                i
                for i, job in enumerate(inputs["runs"])
                if job["slot"] == case_index * 3
                and job["session"] == "cron"
                and job["layout"] == "record"
            )
            actual = tuple(
                r["records"][i][-1] for r in self.record["capture"]["rounds"][1:]
            )
            self.assertEqual(actual, expected)

    def test_raw_card_text_keeps_values_loses_annotations(self):
        for (layout, style, source), row in zip(
            cards.cases(), self.cards["capture"]["fetched"], strict=True
        ):
            with self.subTest(layout=layout, style=style, mode=source["mode"]):
                names, order = cards.sale_card.LAYOUTS[layout]
                expected = " · ".join(
                    names[i] + " " + cards.FIELDS[cards.sale_card.FIELDS[i]]
                    for i in order
                )
                self.assertEqual(expected, row["text"])
                self.assertEqual(row["extractor"], "raw-html")
                if style == "jsonld":
                    self.assertIn("application/ld+json", source["page"])
        for score in self.cards["summary"].values():
            self.assertEqual(
                score,
                {
                    "pages": 20,
                    "source_marked": 16,
                    "all_values": 20,
                    "markers": 0,
                    "same_as_plain": 20,
                    "raw_html": 20,
                },
            )

    def test_default_page_and_stale_offset(self):
        summary = self.index["summary"]
        self.assertEqual(summary["stable"]["direct_hits"], 12)
        self.assertEqual(summary["stable"]["default_hits"], 8)
        self.assertEqual(summary["reversed"]["wrong_job_rejected"], 12)
        for row in self.index["capture"]["rows"]:
            self.assertEqual(row["whole"]["lines"], min(row["count"], 604))

    def test_wrong_context_replayed_reply_and_modified_fixtures(self):
        for path, value in (
            ((1, "pid"), self.record["capture"]["rounds"][0]["pid"]),
            ((1, "records", 0, 2), 2),
            ((1, "records", 0, -1), "done"),
            ((1, "fetched", 1, "text"), "Unknown"),
            ((2, "records", 0, 3), False),
            ((2, "fetched", 2, "parsed", "price"), 999),
        ):
            result = deepcopy(self.record)
            target = result["capture"]["rounds"]
            for k in path[:-1]:
                target = target[k]
            target[path[-1]] = value
            with self.assertRaises(ValueError):
                trial.verify(result)
        modified = deepcopy(self.index)
        modified["capture"]["rows"][0]["directed"][1]["first"] = 1
        with self.assertRaises(ValueError):
            index.verify(modified)
        modified = deepcopy(self.cards)
        modified["capture"]["fetched"][0]["text"] = "unknown"
        with self.assertRaises(ValueError):
            cards.verify(modified)
