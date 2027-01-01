"""Protect the public report's denominators, price boundaries and replay fail states."""

import json
import unittest
from collections import Counter
from copy import deepcopy

from optional.woo import personal_reader as reader
from tools import personal_report as report


class PersonalReport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.capture = json.loads(report.REPORT.read_bytes())
        cls.stages = report.panel(cls.capture)

    def test_summary_with_unknown(self):
        self.assertEqual(report.generate(), report.OUTPUT.read_bytes())
        for method, calls, checks, hits, unknown in (
            ("individual", 96, 45, 16, 0),
            ("shared", 6, 45, 16, 0),
            ("forecast", 6, 18, 13, 0),
            ("forecast_data", 6, 18, 13, 1),
            ("current", 9, 19, 16, 0),
            ("current_data", 9, 19, 16, 0),
        ):
            rows = [case[method] for case in self.stages.values()]
            for k, v in (
                ("hits", hits),
                ("eligible", 16),
                ("public", calls),
                ("private", checks),
                ("unknown", unknown),
                ("other", 0),
            ):
                self.assertEqual(sum(r[k] for r in rows), v)
        all_views = [
            p
            for methods in self.stages.values()
            for t in methods.values()
            for p in t["people"].values()
        ]
        self.assertEqual(len(all_views), 288)
        self.assertEqual(sum(v["samples"] for v in all_views), 69808)
        self.assertEqual(
            Counter(p["result"] for p in all_views),
            {"성공": 90, "무표시": 191, "미상": 1, "누락": 6},
        )
        self.assertEqual(
            self.stages["sparse"]["forecast_data"]["people"]["P11"]["result"], "미상"
        )

    def test_one_won_and_two_kinds_of_withdrawal(self):
        for case, rows in self.stages.items():
            for m, row in rows.items():
                p = row["people"]
                self.assertIsNone(p["P13"]["duration"])
                self.assertIsNotNone(p["P14"]["duration"])
                for k in ("P13", "P14"):
                    self.assertEqual(p[k]["result"], "무표시")
                lost = {k for k, r in p.items() if r["result"] == "누락"}
                if case == "flip" and m.startswith("forecast"):
                    self.assertEqual(lost, {"P04", "P12", "P15"})
                    self.assertEqual(p["P04"]["guess"], p["P04"]["limit"] + 1)
                else:
                    self.assertFalse(lost)
        self.assertEqual(
            self.stages["flip"]["current"]["people"]["P04"]["total"], 90000
        )

    def test_reject_inconsistent_receipts_and_display(self):
        for mutate in (
            "orders",
            "trials",
            "total",
            "eligible",
            "score",
            "applied",
            "screens",
        ):
            sample = deepcopy(self.capture)
            t = sample["trials"][0]
            if mutate == "orders":
                sample["orders"] = 1
            elif mutate == "trials":
                sample["trials"].pop()
            elif mutate in ("screens", "applied"):
                del t[mutate]["P01"]
            else:
                t["screens"]["P01"][mutate] = None
            with self.subTest(change=mutate), self.assertRaises(ValueError):
                report.panel(sample)

    def test_templates_agree_and_refuse_conflict(self):
        for event in self.capture["trials"][0]["history"]:
            view = event["view"]
            for typed in (False, True):
                doc = reader.markup(view, typed)
                self.assertEqual(reader.decode(doc, typed), view)
                changed = doc.replace("15,000원", "14,999원", 1)
                self.assertNotEqual(doc, changed)
                if typed:
                    with self.assertRaises(RuntimeError):
                        reader.decode(changed, typed)
                for bad in (doc + "extra", doc * 2):
                    with self.assertRaises(RuntimeError):
                        reader.decode(bad, typed)
