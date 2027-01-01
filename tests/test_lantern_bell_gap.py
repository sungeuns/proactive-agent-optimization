"""Check window-level causality and compare exact expectation with path enumeration."""

import itertools
import tempfile
import unittest
from collections import Counter
from pathlib import Path

from optional import lantern_bell_gap as g


class Gap(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = g.verify()
        cls.timeline = cls.doc["timeline"]

    def test_observed_baseline(self):
        self.assertEqual(
            g.opportunity(self.timeline),
            [1, 3, 4, 5, 8, 9, 10, 12, 13, 14, 15, 16, 17, 18, 21, 22, 23, 24, 25],
        )
        self.assertEqual(len(self.doc["sqlite"]), 756)

    def test_absent_at_expiry(self):
        _, r = g.score(self.timeline, [])
        self.assertEqual((r["hits0"], r["hits27"], r["missed_all"]), (0, 0, 19))
        self.assertEqual(g.score(self.timeline, [0, 26])[1]["hits27"], 0)

    def test_either_of_two(self):
        for online, want in [([1], [1]), ([2], [2]), ([1, 2], [1])]:
            picks, r = g.score(self.timeline, online)
            self.assertEqual(picks, want)
            self.assertEqual(r["hits27"], 1)
        self.assertEqual(g.score(self.timeline, [2])[1]["second"], 1)

    def test_sqlite_reappearing(self):
        with tempfile.TemporaryDirectory() as d:
            picks, hits = g.sqlite_run(Path(d) / "state", g.source(), [2, 5])
            self.assertEqual(picks, [2])
            self.assertEqual(hits, 1)
        _, r = g.score(self.timeline, [2, 5])
        self.assertEqual((r["hits1"], r["merged"], r["missed_all"]), (2, 1, 17))

    def test_counterexample(self):
        _, r = g.score(["A", None, "A", "A"], [0, 3])
        self.assertEqual((r["hits0"], r["hits1"], r["hits2"]), (1, 1, 2))
        _, r = g.score(["A", None, "A", "A"], [0, 2, 3])
        self.assertEqual(r["hits27"], 2)

    def test_exact_probabilities(self):
        timeline = ["A", None, "B", "A", "A", "B", None]
        for prob, d in [(0.1, 0), (0.25, 4), (0.5, 8), (0.75, 4)]:
            brute = Counter()
            for bits in itertools.product((0, 1), repeat=len(timeline)):
                weight = 1
                for i, observed in enumerate(bits):
                    missing = (
                        prob
                        if not d or i == 0
                        else prob / ((1 - prob) * d)
                        if bits[i - 1]
                        else 1 - 1 / d
                    )
                    weight *= 1 - missing if observed else missing
                _, stats = g.score(timeline, [i for i, t in enumerate(bits) if t])
                for k, x in stats.items():
                    brute[k] += weight * x
            for key, n in g.expected(timeline, prob, d).items():
                self.assertAlmostEqual(brute[key], n, places=7)

    def test_splits(self):
        for rows in self.doc["summary"].values():
            self.assertEqual(sum(r["trials"] for r in rows.values()), 378)
            for r in rows.values():
                self.assertEqual(
                    r["hits0"] + r["merged"] + r["missed_all"], r["trials"] * 19
                )
                self.assertEqual(r["hits1"], r["reachable"])
                self.assertEqual(r["hits1"], r["hits27"])

    def test_tamper(self):
        rows = list(self.doc["sqlite"])
        rows[0] = [*rows[0][:3], [], 0]
        with self.assertRaises(ValueError):
            g.package(rows)

    def test_merged_are_content_matches(self):
        samples = g.source()
        counts = Counter()
        for (kind, _, _), online in g.schedules(len(self.timeline)):
            for j, t in zip([-1] + online, online):
                row = g.step(self.timeline, j, t)
                if row["hits1"] > row["hits0"]:
                    self.assertEqual(samples[j + 1][0], samples[t + 1][0])
                    counts[kind] += 1
        self.assertEqual(counts, {"outage": 37, "period": 37})


if __name__ == "__main__":
    unittest.main()
