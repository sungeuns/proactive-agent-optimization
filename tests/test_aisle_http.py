"""No node server or source files required for the pinned sparse HTTP checks."""

import unittest
from copy import deepcopy
from unittest.mock import patch

from optional import aisle_http as lab
from tools.sale_times import Invalid


class AisleHTTP(unittest.TestCase):
    def setUp(self):
        with (
            patch.object(lab.panel, "load", side_effect=AssertionError),
            patch.object(lab.subprocess, "run", side_effect=AssertionError),
        ):
            self.data = lab.check()

    def test_no_future_in_cohort(self):
        catalog = {i: (i // 4, i + 100) for i in range(800)}
        days = [{} for _ in range(30)]
        days[15] = {k: 100 for k in catalog if k % 3}
        ids, groups = lab.cohort(catalog, days)
        self.assertEqual(len(ids), 400)
        self.assertEqual(len(set().union(*groups)), 128)
        self.assertTrue(set().union(*groups) <= days[15].keys())
        days[16] = {i: 1 for i in groups[0]}
        days[29] = {k: 200 for k in ids}
        self.assertEqual((ids, groups), lab.cohort(catalog, days))

    def test_sparse_watch_totals_and_channels(self):
        rows = self.data["summary"]
        req = 0
        for n, lower, first, num_groups in [
            ("1", 35, 5, 8),
            ("4", 100, 16, 32),
            ("16", 402, 66, 117),
        ]:
            r = rows[n]
            self.assertEqual(
                (r["lower"], r["first"], r["groups"]), (lower, first, num_groups)
            )
            cases = r["costs"]
            for cost in cases.values():
                req += cost["get"] + cost["head"]
                self.assertEqual(
                    cost["total"], cost["body"] + cost["request"] + cost["response"]
                )
            self.assertEqual(cases["range"]["partial"], 14 * num_groups)
            self.assertEqual(cases["ignored"]["get"], 112)
            self.assertEqual(cases["ignored"]["partial"], 0)
            self.assertEqual(cases["ignored"]["headBytes"], 24184)
            self.assertEqual(cases["range"]["headBytes"], 24184)
            self.assertEqual(cases["w14"]["total"], 652048)
            self.assertEqual(cases["range"]["beatsW14"], 8 if n == "1" else 0)
            self.assertEqual(cases["blocks"]["beatsW14"], 0 if n == "16" else 8)
            self.assertLess(cases["batch"]["total"], cases["blocks"]["total"])
        self.assertEqual(req, 9100)

    def test_tampering_rejected_even_after_resumming(self):
        for mode, field in [
            ("range", "head"),
            ("range", "body"),
            ("range", "partial"),
            ("ignored", "get"),
            ("ignored", "headBytes"),
            ("ignored", "body"),
            ("blocks", "partial"),
            ("single", "get"),
        ]:
            data = deepcopy(self.data)
            data["traces"][1]["4"]["costs"][mode][field] += 1
            data["summary"] = lab.summarize(data["traces"])
            with self.assertRaises(Invalid):
                lab.verify(data)

    def test_aggregation_has_no_per_item_identifiers(self):
        for cohort in self.data["traces"]:
            for sample in cohort.values():
                self.assertEqual(
                    set(sample), {"first", "missing", "lower", "groups", "costs"}
                )
        for row in self.data["daily"]:
            self.assertEqual(
                set(row), {"day", "stride", "observed", "blocks", "candidates"}
            )

    def test_static_paths_and_initial_format_are_distinct(self):
        study = self.data["study"]
        cost = {
            k: [sum(col) for col in zip(*v["totals"], strict=True)]
            for k, v in study.items()
        }
        for mode, cross, limits in (
            ("16", 6, (167, 257)),
            ("64", 10, (30, 81)),
            ("256", 15, (3, 27)),
        ):
            counts = list(map(int, study[mode]["occupancy"]))
            self.assertEqual((min(counts), max(counts)), limits)
            self.assertEqual(
                next(i for i, n in enumerate(cost[mode], 1) if n > 652048), cross
            )
            self.assertLess(max(cost[mode]), 1429496)
        self.assertEqual(cost["64"][0], 66289)
        self.assertEqual(self.data["summary"]["1"]["costs"]["blocks"]["total"], 65043)
        for i in range(16):
            self.assertEqual(
                min(cost, key=lambda k: cost[k][i]), "single" if i == 0 else "batch"
            )
        self.assertEqual(sum(v["get"][-1] for v in study.values()) + 15 * 112, 8064)

    def test_reject_inconsistent_follow_up(self):
        data = deepcopy(self.data)
        data["study"]["256"]["request"][1] -= 1
        with self.assertRaises(Invalid):
            lab.verify(data)
        data = deepcopy(self.data)
        data["study"]["16"]["occupancy"]["1"] = 1
        with self.assertRaises(Invalid):
            lab.verify(data)

    def test_prearranged_and_daily_metadata_are_separate(self):
        fresh = self.data["discovery"]
        self.assertEqual(sum(row["get"] for row in fresh.values()), 560)
        totals = {key: lab.total(row) for key, row in fresh.items()}
        self.assertEqual(
            totals,
            {
                "all": 1432208,
                "w14": 654416,
                "block": 45832,
                "metadata": 41328,
                "direct": 33231,
            },
        )
        self.assertLess(totals["direct"], totals["block"])
        self.assertLess(totals["block"] * 10, totals["w14"])
        self.assertGreater((totals["metadata"] + totals["block"]) * 10, totals["w14"])
        for field in ("body", "request", "response", "get"):
            changed = deepcopy(self.data)
            changed["discovery"]["metadata"][field] = 0
            with self.assertRaises(Invalid):
                lab.verify(changed)
