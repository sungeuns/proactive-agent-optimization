"""Replay and falsification tests for the five paired display policies."""

import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from optional import catch_renew_cutoff as lab


class FinalScreens(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.record = json.loads(lab.OUT.read_bytes())
        cls.rows = lab.verified()

    def test_five_policies_and_opportunity_denominators(self):
        self.assertEqual(len(self.rows), 105)
        self.assertEqual(sum(row["count"] for row in self.rows), 13335)
        self.assertEqual(
            len({(r["part"], r["scene"], r["mode"]) for r in self.rows}), 105
        )
        totals = lab.totals(self.rows)
        expected = {
            "subscription": (9, 6, 14, 54, 63, 36),
            "read": (9, 6, 12, 49, 81, 33),
            "cutoff": (6, 6, 5, 23, 75, 27),
            "quick": (9, 9, 9, 41, 81, 31),
            "both": (6, 6, 6, 26, 75, 27),
        }
        self.assertEqual(set(totals), set(expected))
        for mode, actual in totals.items():
            self.assertEqual(actual["expected"], 9)
            self.assertEqual(actual["hit"], actual["ack"])
            self.assertEqual(
                tuple(
                    actual[k]
                    for k in (
                        "full",
                        "hit",
                        "wrong",
                        "wrong_samples",
                        "reads",
                        "notifications",
                    )
                ),
                expected[mode],
            )

    def test_truth_is_independent_of_published_cutoff(self):
        for r in self.rows:
            scene, mode = r["scene"], r["mode"]
            early = mode in ("cutoff", "both")
            self.assertEqual(r["expected"], scene in ("steady", "enough", "extended"))
            if scene == "brief":
                self.assertEqual(r["short"], early)
                self.assertEqual(r["wrong"], not early)
            if scene == "enough":
                self.assertEqual(r["full"], 1)
                self.assertEqual(r["hit"], mode in ("cutoff", "quick", "both"))
            if scene == "extended":
                self.assertIsNone(r["change"])
                self.assertEqual(r["hit"], not early)
            if scene == "premature":
                self.assertLess(r["change"], 1320)
                self.assertEqual(r["wrong"] + r["straddle"], 1)
            if scene == "unscheduled":
                self.assertIsNone(r["notice"])
                self.assertEqual(r["wrong"], 1)
        (cross,) = [r for r in self.rows if r["straddle"]]
        self.assertEqual(
            (cross["scene"], cross["mode"], cross["blank"] - cross["change"]),
            ("premature", "cutoff", 7),
        )

    def test_exact_second_and_largest_sample_gap(self):
        points = [0, 150, 300, 450, 600, 750, 900, 1000]
        self.assertTrue(lab.enough(points))
        self.assertFalse(lab.enough(points[:-1] + [999]))
        self.assertFalse(lab.enough([0, 151, *points[2:]]))
        self.assertFalse(lab.enough([]))

    def test_case_reassembly_rejects_disagreement(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = []
            for run, trial in zip(lab.RUNS, self.record["main"], strict=True):
                folder = Path(tmp) / run
                folder.mkdir()
                paths.append(folder)
                (folder / "trial.json").write_text(json.dumps(trial))
                for c in trial["cases"]:
                    (folder / (c["scene"] + ".json")).write_text(json.dumps(c))
            self.assertEqual(lab.capture(paths), self.record)
            (paths[-1] / "enough.json").write_text("{}")
            with self.assertRaises(ValueError):
                lab.capture(paths)
            with self.assertRaises(ValueError):
                lab.capture(paths[::-1])

    def test_sources_package_and_trial_hashes(self):
        with (
            patch.object(lab.build, "package", return_value=b"other"),
            self.assertRaises(ValueError),
        ):
            lab.audit(self.record)
        for key in ("inputs", "app", "order", "template"):
            altered = copy.deepcopy(self.record)
            first = altered["main"][0]
            if key == "inputs":
                altered["inputs"].clear()
            if key == "app":
                first["app"] = "0" * 64
            if key == "order":
                first["cases"].reverse()
            if key == "template":
                first["templates"][0].clear()
            with self.subTest(key=key), self.assertRaises(ValueError):
                lab.audit(altered)

    def test_lane_audit_independent_of_trial_hash(self):
        case = self.record["main"][0]["cases"][3]
        lane = next(x for x in case["lanes"] if x["mode"] == "cutoff")
        self.assertEqual(lab.score(case, lane, 0, 3)["hit"], 1)
        for key in (
            "gap",
            "at",
            "open",
            "limit",
            "end",
            "before",
            "amount",
            "queue",
            "time",
            "reads",
        ):
            x = copy.deepcopy(lane)
            if key == "gap":
                x["evidence"][3] += 1
            if key == "at":
                x["at"] = case["target"]
            if key == "open":
                x["opened"] = x["frames"][1][1][0] + 1
            if key == "limit":
                x["limit"] += 1
            if key == "end":
                x["done"] = x["limit"]
            if key == "before":
                x["before"][5] += 1
            if key == "amount":
                x["after"][3] = 4000
            if key == "queue":
                x["paused"][2] = 0
            if key == "time":
                x["frames"][1][1][2] = x["frames"][1][1][1]
            if key == "reads":
                x["reads"] -= 1
            with self.subTest(key=key), self.assertRaises(ValueError):
                lab.score(case, x, 0, 3)
