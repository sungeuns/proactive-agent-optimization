"""Verify both extraction caps, raw sources, negative controls and the report."""

import hashlib
import json
import unittest

from optional import announcement_limits as study
from optional.announcement_panel import STYLES, panel, read
from optional.announcement_reads import REPORT
from optional.woo import excerpt_trial
from tools.announcement_report import payload
from tools.public_time import compare


class Announcements(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.limits = json.loads(study.REPORT.read_bytes())

    def test_common_excerpts(self):
        data = json.loads(REPORT.read_bytes())
        self.assertEqual(data["max_chars"], 4096)
        original = self.limits[0]["pages"]
        for fixture, row in zip(panel(), data["cases"], strict=True):
            self.assertEqual(row["id"], fixture["id"])
            self.assertEqual(row["expected"], fixture["expected"])
            for mode in ("text", "markdown"):
                for s in STYLES:
                    r = row["results"][s][mode]
                    self.assertEqual(r["requests"], 1)
                    self.assertNotIn("datetime=", r["text"])
                    self.assertNotIn("validFrom", r["text"])
                    self.assertEqual(r["extractor"], "readability")
                    self.assertLessEqual(r["length"], 4096)
                    if s in ("time", "markup"):
                        self.assertEqual(
                            r["text"], row["results"]["plain"][mode]["text"]
                        )
                    result = original[row["id"] + "." + s]["results"][mode]
                    self.assertEqual(result["bytes"], len(r["text"].encode()))
                    self.assertEqual(result["value"], read(r["text"], broad=True))
                    self.assertEqual(result["truncated"], r["truncated"])
                    if s in ("time", "markup", "plain"):
                        self.assertIsNone(read(r["text"]))

    def test_recompute_each_candidate(self):
        self.assertEqual([r["max_chars"] for r in self.limits], [4096, 20000])
        pages = study.inputs()
        self.assertEqual(len(pages), 155)
        for study_row in self.limits:
            rows = study_row["pages"]
            self.assertEqual(pages.keys(), rows.keys())
            self.assertEqual(study.scores(rows), study_row["scores"])
            for key, page in pages.items():
                receipt = rows[key]
                md = isinstance(page, dict)
                body = page["notice.md"] if md else page
                self.assertEqual(
                    receipt["media"], "text/markdown" if md else "text/html"
                )
                self.assertEqual(
                    receipt["sha256"], hashlib.sha256(body.encode()).hexdigest()
                )
                for m in receipt["results"].values():
                    self.assertIs(type(m["truncated"]), bool)
                    self.assertEqual(
                        m["usable"], None if m["truncated"] else m["value"]
                    )
                    self.assertEqual(
                        m["accept"], "text/markdown, text/html;q=0.9, */*;q=0.1"
                    )
                    self.assertEqual(
                        m["extractor"], "cf-markdown" if md else "readability"
                    )
            narrow = study_row["max_chars"] == 4096
            for case in panel():
                for style in (*STYLES, "short", "negotiated"):
                    compact = style in ("short", "negotiated")
                    k = case["id"] + "." + style
                    if compact and case["expected"] is None:
                        self.assertNotIn(k, rows)
                        continue
                    for m in rows[k]["results"].values():
                        clipped = (
                            narrow
                            and not compact
                            and case["kind"] in ("front", "buried")
                        )
                        self.assertEqual(m["truncated"], clipped)
                        hidden = not compact and case["kind"] == "boxed"
                        self.assertEqual(
                            m["usable"], None if clipped or hidden else case["expected"]
                        )

    def test_conflict_in_removed_section(self):
        first = study.split_cases()[0][0][1]
        for limit in self.limits:
            rows = limit["pages"]
            for mode in ("text", "markdown"):
                self.assertIsNone(rows["shown"]["results"][mode]["usable"])
                self.assertIsNone(rows["below"]["results"][mode]["usable"])
                self.assertEqual(rows["aside"]["results"][mode]["usable"], first)
                self.assertFalse(rows["aside"]["results"][mode]["truncated"])

    def test_receipt_verifier_on_measured_payloads(self):
        data = json.loads(excerpt_trial.REPORT.read_bytes())
        for t in data["trials"]:
            hint = {
                "sku": "UTC",
                "validFrom": excerpt_trial.stamp(t["base"] // 1000 + t["spec"][2]),
            }
            samples = t["extraction"]["samples"]
            for sample in samples[-2:]:
                receipt = sample["results"]["text"]
                compare(
                    hint,
                    json.dumps({k: receipt[k] for k in ("text", "truncated")}).encode(),
                )
            self.assertEqual(
                samples[-1]["results"]["text"]["text"],
                samples[-2]["results"]["text"]["text"],
            )

    def test_viewer_totals(self):
        cases = payload()["cases"]
        self.assertEqual(len(cases), 14)
        self.assertEqual(sum(j["samples"] for t in cases for j in t["jobs"]), 36824)
        for key, want in (
            ("strict", [3, 4, 3, 4, 6, 6, 9, 9]),
            ("spill", [4, 4, 4, 2, 2, 2, 0, 0]),
        ):
            self.assertEqual(
                [sum(t["jobs"][i][key] for t in cases[:12]) for i in range(8)], want
            )
        self.assertEqual(
            sum(j["outcome"] == "quiet" for c in cases[12:] for j in c["jobs"]), 16
        )
        self.assertTrue(
            all(c["jobs"][i]["time"] is None for c in cases[10:12] for i in (6, 7))
        )
