"""Reconcile fixed-ID pages, reader boundaries and the original merchant trial."""

import hashlib
import json
import unittest

from optional.woo.lean import watches
from optional.woo.price_pages import CAP, GROUPS, REPORT, parts, summarize
from optional.woo.prices import REPORT as ORIGINAL
from tools import woo_list, woo_watch
from tools.pack_woo import price_package


class PricePages(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        report = json.loads(REPORT.read_bytes())
        cls.report = report
        cls.original = json.loads(ORIGINAL.read_bytes())["stores"][0]["sets"][-1]
        cls.passes = [report[k] for k in ("before", "after")]

    def test_same_artifact_and_candidate_ids_after_edits(self):
        self.assertEqual(self.report["orders"], 0)
        self.assertEqual(
            self.report["plugin_sha256"], hashlib.sha256(price_package()).hexdigest()
        )
        for step, phase in zip(self.passes, ("before", "after"), strict=True):
            doc, full = step["pair"]["prices"], step["pair"]["native"]
            self.assertEqual(doc["items"], self.original[phase]["items"])
            self.assertEqual(step["decisions"], self.original[phase]["decisions"])
            rows = watches([r["id"] for r in full])
            self.assertEqual(len(rows), 100)
            self.assertEqual(woo_watch.shortlist(rows, [full]), step["decisions"])
            self.assertEqual(
                woo_list.review(doc, rows, "lab-kr", doc["observed"], 30),
                step["decisions"],
            )
            for size in GROUPS:
                self.assertEqual(
                    woo_list.build(
                        parts(full, size), "lab-kr", doc["observed"], doc["until"]
                    ),
                    doc,
                )
        before, after = [set(r["decisions"]["confirm_cart"]) for r in self.passes]
        self.assertEqual((len(before - after), len(after - before)), (30, 19))

    def test_each_dispatched_page_and_partial_final_group(self):
        for step in self.passes:
            agent = step["reader"]
            self.assertEqual(agent["openclaw"], "2026.12.12")
            self.assertEqual(agent["max_chars"], CAP)
            expected = {str(n): parts(step["pair"]["native"], n) for n in GROUPS}
            expected["text"] = [step["pair"]["prices"]]
            self.assertEqual(set(agent["pages"]), set(expected))
            self.assertEqual(set(step["costs"]), set(expected))
            for key, pages in expected.items():
                reads = agent["pages"][key]
                costs = summarize(pages, step["sql"][key], reads)
                self.assertEqual(costs, step["costs"][key])
                self.assertEqual(
                    [r["truncated"] for r in reads],
                    [key != "text" and len(p) > 7 for p in pages],
                )
                self.assertEqual(costs["whole_cohort"], key in ("1", "6", "7", "text"))
                self.assertEqual(
                    costs["items_on_complete_pages"],
                    {"8": 4, "25": 0, "100": 0}.get(key, 100),
                )
            total = sum(v["requests"] for v in step["costs"].values())
            self.assertEqual(total, 151)
            self.assertEqual(step["costs"]["7"]["requests"], 15)

    def test_missing_or_reordered_page_cannot_verify(self):
        step = self.passes[0]
        pages = parts(step["pair"]["native"], 7)
        reads = step["reader"]["pages"]["7"]
        for broken in (reads[:-1], list(reversed(reads)), [reads[0]] * len(reads)):
            with self.assertRaises(RuntimeError):
                summarize(pages, step["sql"]["7"], broken)
        with self.assertRaises(RuntimeError):
            summarize(pages[:-1], step["sql"]["7"][:-1], reads[:-1])
