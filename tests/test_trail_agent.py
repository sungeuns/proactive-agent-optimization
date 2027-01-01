"""Replay only the saved hashes of the offline, paired tool experiment."""

import json
import unittest
from copy import deepcopy

from optional import trail_agent as a


class TrailAgentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.saved = json.loads(a.REPORT.read_bytes())
        cls.results = cls.saved["results"]
        cls.cases, cls.index = a.verified(cls.saved["capture"])

    def test_observed_calls_and_distinct_cache_preparations(self):
        a.verify(self.saved)
        self.assertEqual(len(self.cases), 78)
        self.assertEqual(len(self.index), 1404)
        self.assertEqual(
            (
                self.saved["calls"],
                self.saved["gets"],
                self.saved["reads"],
                self.saved["primed"],
            ),
            (1404, 1308, 474, 96),
        )
        for t, s in enumerate(self.cases):
            self.assertEqual(len(s["start"]), 100)
            self.assertEqual(
                self.index[t, "whole", 4096]["gets"], int(s["case"] != "cached")
            )
            self.assertEqual(self.index[t, "direct", 4096]["gets"], 1)
        for term in ("BOARD-", "offerwatch.invalid", "<pre>"):
            self.assertNotIn(term, a.REPORT.read_text())

    def test_identical_approved_items_and_rank(self):
        for i, trial in enumerate(self.cases):
            whole = self.index[i, "whole", 4096]["rows"]
            front = self.index[i, "first", 4096]["rows"]
            self.assertEqual(sorted(front), whole)
            self.assertEqual(len(whole), 99 if trial["case"] == "removed" else 100)
            if trial["case"] in ("old", "cached"):
                self.assertEqual(whole, sorted(trial["start"].values()))
                continue
            self.assertEqual(whole, sorted(trial["current"].values()))
            target = trial["id"]
            low = trial["current"][target]
            self.assertIn(low, self.index[i, "first", 1536]["rows"])
            if target % 10 == 7:
                initial = trial["start"][target]
                self.assertEqual(initial[:3], low[:3])
                self.assertEqual((initial[3], low[3]), (4000, 3000))
                self.assertEqual(low[2] + low[3], 100000)

    def test_limits_gap_persistence_and_field_parity(self):
        for i, s in enumerate(self.cases):
            for suffix, key, maximum in [("", "note", 4), ("16", "wide", 16)]:
                note = s[key]
                self.assertLessEqual(len(note["rows"]), maximum)
                self.assertEqual(
                    self.index[i, "trail" + suffix + "_html", 4096]["note"],
                    self.index[i, "trail" + suffix + "_json", 4096]["note"],
                )
                if (
                    s["case"] in ("cold", "seventeen", "removed")
                    or maximum == 4
                    and s["case"] in ("five", "sixteen")
                ):
                    self.assertIsNone(note["from"])
                    self.assertEqual(note["rows"], [])
                elif s["case"] == "gap":
                    self.assertNotEqual(note["from"], s["last"])
                elif s["case"] == "persist":
                    self.assertEqual(note["at"] - note["read"], 5)
                    self.assertEqual(note["from"], s["last"])
                elif s["case"] == "sixteen":
                    self.assertEqual(len(note["rows"]), 16)
                    self.assertTrue(self.index[i, "trail16_json", 1536]["truncated"])
                    self.assertFalse(self.index[i, "trail16_html", 1536]["truncated"])

    def test_budget_and_denominators(self):
        for key, r in self.results.items():
            total = r["total"]
            self.assertEqual(total["eligible"], 72)
            self.assertEqual(total["valid"] + total["missed"], 72)
            self.assertEqual(total["wrong_amount"] + total["false"], 0)
            self.assertEqual(
                r["cases"]["cached"]["valid"] + r["cases"]["old"]["valid"], 0
            )
            self.assertEqual(sum(r["ranks"]), total["valid"])
            self.assertLessEqual(total["gets"], 78 * a.BUDGETS[key.split("/")[0]][2])
        for name, scores in {
            "two": [20, 60, 60, 20, 24, 24, 36, 36],
            "short": [20, 20, 60, 20, 24, 24, 36, 32],
            "small": [0, 0, 0, 0, 24, 24, 36, 32],
            "three": [60] * 8,
            "three_short": [60] * 8,
        }.items():
            self.assertEqual(
                [self.results[name + "/" + v]["total"]["valid"] for v in a.VIEWS[:-1]],
                scores,
            )
        self.assertEqual(self.results["short/whole"]["ranks"], [20, 0, 0])
        self.assertEqual(self.results["short/first"]["ranks"], [20, 20, 20])
        self.assertEqual(self.results["short/trail16_json"]["ranks"], [12, 10, 10])

    def test_direct_confirmation_and_extra_call(self):
        for kind, gets, size in [
            ("whole", 138, 280678),
            ("trail_json", 174, 165658),
            ("trail16_json", 162, 127496),
        ]:
            r = self.results["three/" + kind]
            self.assertEqual((r["total"]["gets"], r["total"]["bytes"]), (gets, size))
            self.assertEqual(r["cases"]["repriced"]["unverified_amount"], 6)
            self.assertEqual(r["cases"]["withdrawn"]["unverified_false"], 6)
        for case in ["five", "sixteen", "seventeen", "gap", "cold", "removed"]:
            self.assertEqual(self.results["two/trail_json"]["cases"][case]["valid"], 0)
            self.assertEqual(
                self.results["three/trail_json"]["cases"][case]["valid"], 6
            )

    def test_reject_mutations(self):
        for key, value in [
            ("gets", 0),
            ("inline", 0),
            ("bytes", 0),
            ("prefix_sha256", "bad"),
        ]:
            bad = deepcopy(self.saved["capture"])
            bad["out"][0][key] = value
            with self.assertRaises(ValueError):
                a.verified(bad)
        bad = deepcopy(self.saved)
        bad["results"]["two/whole"]["total"]["valid"] = 72
        with self.assertRaises(ValueError):
            a.verify(bad)
