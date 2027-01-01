"""Independent small allocation oracles, chronology and replay invariants."""

import itertools
import unittest
from collections import Counter
from pathlib import Path

from optional import catch_renew_pressure as p


def optimum(options, stock):
    best = 0
    for decisions in itertools.product(*[(None, *z) for z in options]):
        counts = Counter(x for x in decisions if x is not None)
        if all(counts[k] <= stock.get(k, 0) for k in counts):
            best = max(best, sum(counts.values()))
    return best


def demo(options, cap=1):
    return p.Crowd(len(options), list(range(len(options))), options, cap, False)


class PressureTest(unittest.TestCase):
    def test_pinned(self):
        doc = p.verify()
        first = doc["earlier"]["uk"]["cases"]["base"][0]
        first["effects"]["refill"]["served"] += 1
        with self.assertRaises(ValueError):
            p.validate(doc)

    def test_separate_archive_path(self):
        with self.assertRaises(FileNotFoundError):
            p.replay(Path(__file__).parent / "unused-pressure-data")

    def test_order_timing(self):
        # Twenty-five incumbents occupy the list. Today's purchases cannot enter.
        pre = [(1, i, (str(i),)) for i in range(25)]
        now = [(2, 51, ("fresh", "2")), (3, 52, ("fresh",)), (4, 53, ("fresh",))]
        days = {-29: [(0, i, ("fresh",)) for i in range(10)], -1: pre, 0: now, 1: now}
        first, second, *_ = list(p.groups(days, 1, True, 3, False))
        self.assertEqual(first, (3, [51], [("2",)]))
        self.assertEqual(second[1], [51, 52, 53])
        self.assertEqual(
            next(iter(p.groups(days, 1, False, 1, False)))[2], [("fresh",)] * 3
        )

    def test_exhaustive_matching(self):
        choices = [(), ("a",), ("b",), ("c",), ("a", "b"), ("b", "c"), ("a", "c", "b")]
        for options in itertools.product(choices, repeat=3):
            for capacity in ((1, 1, 1), (1, 2, 0), (0, 1, 0)):
                stock = dict(zip("abc", capacity, strict=True))
                actual = p.matching(range(len(options)), options, stock)
                self.assertEqual(len(actual), optimum(options, stock))
                self.assertTrue(all(k in options[i] for i, k in actual.items()))
                self.assertFalse(Counter(actual.values()) - Counter(stock))

    def test_augmenting_path_and_refusal(self):
        crowd = demo([("a", "b"), ("b", "c"), ("a",)])
        yes = {0, 1, 2}
        self.assertEqual(crowd.run("pack", yes, False, None)[0], {0, 1})
        self.assertEqual(crowd.run("match", yes, False, None)[0], yes)
        _, row = crowd.run("match", yes, True, None)
        self.assertEqual(row["refused"], 2)
        self.assertEqual(row["served"], 1)

    def test_single_use_and_retry(self):
        crowd = demo([("a",), ("b",), ("a", "b", "c")])
        _, r = crowd.run("retry", {0, 1, 2}, False, None)
        self.assertEqual(
            (r["alerts"], r["attempts"], r["denied"], r["served"]), (3, 4, 1, 3)
        )
        self.assertEqual(r["other"], 1)

    def test_withheld_late_arrival(self):
        crowd = demo([("a",)] * 12)
        active = {10, 11}
        for name in ("once", "pack", "double"):
            self.assertEqual(crowd.run(name, active, False, None)[0], set())
        served, row = crowd.run("refill", active, False, None)
        self.assertEqual(served, {10})
        self.assertEqual((row["denied"], row["alerts"], row["silent"]), (1, 12, 10))
        self.assertEqual(crowd.run("rank", active, False, None)[0], {10})
        crowd.closed = {"a"}
        self.assertEqual(crowd.run("rank", active, False, None)[0], set())
        self.assertEqual(crowd.run("blast", active, False, None)[0], {10})

    def test_pairing_and_silence(self):
        crowd = demo([("a",)] * 5)
        active = {2, 4}
        old, _ = crowd.run("blast", active, False, None)
        now, row = crowd.run("rank", active, False, old)
        self.assertEqual((old, now), ({2}, {4}))
        self.assertEqual((row["gain"], row["loss"]), (1, 1))
        for name in p.MODES:
            _, r = crowd.run(name, set(), False, None)
            self.assertEqual(r["served"], 0)
            self.assertEqual(r["alerts"], r["silent"])

    def test_empty_cohort(self):
        runs = p.scenario({}, p.BASE, 168)
        for row in runs:
            p.audit(row, p.BASE)
            self.assertEqual(row["counts"]["empty"], 24)

    def test_day_and_week_totals(self):
        for data in p.verify()["markets"].values():
            cases = data["cases"]
            self.assertEqual(cases["day"][0]["counts"]["windows"], 168)
            self.assertEqual(cases["month"][0]["counts"]["windows"], 6)
            self.assertEqual(cases["base"][0]["counts"]["windows"], 24)
            for row in cases["base"]:
                self.assertEqual(
                    row["effects"]["retry"]["alerts"], row["counts"]["eligible"]
                )
