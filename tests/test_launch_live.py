"""Require actual start job, independent cart and screen evidence for both builds."""

import json
import unittest
from copy import deepcopy

from optional import launch_check as study
from tools.sale_times import Invalid


class Live(unittest.TestCase):
    def test_recordings(self):
        live = study.report()
        self.assertEqual(live, json.loads(study.REPORT.read_bytes()))
        for label, counts in (
            (
                "first",
                {"html": 2, "sentence": 3, "regular": 2, "grouped": 3, "same": 3},
            ),
            (
                "revised",
                {
                    "regular": 2,
                    "same": 1,
                    "grouped": 1,
                    "revised_html": 3,
                    "revised_json": 3,
                },
            ),
        ):
            data = live[label]
            self.assertEqual(len(data["cases"]), 6)
            for mode, n in counts.items():
                self.assertEqual(
                    [
                        data["totals"][mode][k]
                        for k in ("eligible", "hit", "reads", "carts", "requests")
                    ],
                    [4, n, 12, n, 12 + 3 * n],
                )
            for c in data["cases"].values():
                self.assertEqual(c["same"]["hit"], c["grouped"]["hit"])
                if label == "revised":
                    self.assertEqual(c["revised_json"]["hit"], c["revised_html"]["hit"])
                for r in c.values():
                    if r["hit"]:
                        self.assertTrue(r["eligible"])
                        self.assertGreaterEqual(r["visible_ms"], 3000)
                    if not r["eligible"]:
                        self.assertEqual(r["carts"], 0)

    def test_repeat_decisions(self):
        data = study.report()
        self.assertNotEqual(data["revised"]["kit"], data["repeat"]["kit"])
        for name, rows in data["revised"]["cases"].items():
            for mode, row in rows.items():
                earlier = data["repeat"]["cases"][name][mode]
                for key in (
                    "hit",
                    "eligible",
                    "requests",
                    "files",
                    "carts",
                    "revision",
                ):
                    self.assertEqual(row[key], earlier[key])

    def test_missing_file_cannot_claim_delivery(self):
        lost = study.load("lost", True)
        sha = study.package(True)
        result = study.check("lost", True, lost, sha)
        self.assertFalse(result["revised_json"]["hit"])
        self.assertTrue(result["regular"]["hit"])
        lost["provided"] = lost["edit"]["completed"] + 500
        with self.assertRaises(Invalid):
            study.check("lost", True, lost, sha)

    def test_tampered_trace_or_scope_is_rejected(self):
        src = study.load("delay", True)
        sha = study.package(True)
        for key in (
            "kit",
            "frames",
            "price",
            "when",
            "network",
            "revision",
            "sale",
            "signal",
            "alert",
        ):
            row = deepcopy(src)
            r = row["lanes"]["revised_json"]
            if key == "kit":
                row["kit"] = "0" * 64
            if key == "frames":
                r["frames"]["ticks"][2] += 700
            if key == "price":
                row["new_pair"]["admin"][0]["sale_price"] = "95000"
            if key == "when":
                row["new_files"]["html"] = row["files"]["html"]
            if key == "network":
                r["checks"][1]["private"].pop()
            if key == "revision":
                r["revision"]["result"]["reads"] = 2
            if key == "sale":
                row["active"]["result"]["total"] += 1
            if key == "signal":
                row["start"]["result"]["signals"] = [{}]
            if key == "alert":
                r["checks"][1]["alerts"][0]["total"] = 0
            with self.subTest(key=key), self.assertRaises(ValueError):
                study.check("delay", True, row, sha)

    def test_default_profile_excludes_first_phase_public_hints(self):
        row = study.load("short", False)
        row["preview"]["hint"] = {"check_at": row["epoch"] // 1000 + 4}
        with self.assertRaises(Invalid):
            study.check("short", False, row, study.package(False))
