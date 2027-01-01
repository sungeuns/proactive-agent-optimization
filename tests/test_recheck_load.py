"""Offline checks for the recorded thread intervals and every receipt revision."""

import json
import math
import unittest
from copy import deepcopy

from optional import recheck_load as lab
from tools.notice_changes import page


def active(spans):
    return max(
        (sum(left <= point < right for left, right in spans) for point, _ in spans),
        default=0,
    )


def percentiles(samples):
    ordered = sorted(samples)
    if not ordered:
        return {"n": 0}
    n = len(ordered)
    return {
        "n": n,
        "p50": ordered[(n - 1) // 2],
        "p95": ordered[math.ceil(95 * n / 100) - 1],
        "max": ordered[-1],
    }


class Load(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads(lab.REPORT.read_bytes())

    def test_panel(self):
        lab.validate(self.data)
        self.assertEqual(len(self.data["rows"]), 25)
        self.assertEqual(self.data["backlog"], 16)
        with self.assertRaises(ValueError):
            lab.validate(self.data | {"rows": self.data["rows"][:-1]})

    def validate_run(self, row):
        n, scenario, _, mode = row["spec"]
        shared = mode.startswith("one_")
        wait = mode.endswith("wait")
        quiet = scenario == "quiet"
        readers = 1 if shared else n
        stats = row["summary"]
        self.assertEqual(len(row["readers"]), readers)
        self.assertEqual(len(row["applied"]), n)
        self.assertEqual(stats["warm"], readers)
        self.assertEqual(len(row["updates"]), 0 if quiet else 2)
        self.assertEqual(row["updates"], sorted(row["updates"]))
        lengths = [len(page(lab.SKU, t).encode()) for t in lab.TIMES]
        total304 = 0
        size = 0
        spans = []
        for i, calls in enumerate(row["readers"]):
            last = 0
            last_end = -100000
            path = []
            self.assertLessEqual(
                len(calls), (1 if quiet else 2) if wait else (6 if quiet else 3)
            )
            for j, (step, sent, got, status, amount, prior, after) in enumerate(calls):
                self.assertEqual(step, j)
                self.assertGreaterEqual(sent, last_end)
                self.assertGreaterEqual(got, sent)
                self.assertEqual(prior, last)
                self.assertIn(after, range(prior, 3))
                self.assertNotEqual(prior, 2)
                self.assertEqual(status, 304 if prior == after else 200)
                self.assertEqual(amount, 0 if status == 304 else lengths[after])
                if quiet:
                    self.assertEqual(status, 304)
                elif after:
                    self.assertGreaterEqual(got, row["updates"][after - 1])
                if not quiet and after < 2:
                    self.assertLessEqual(sent, row["updates"][after])
                if status == 200:
                    path.append((after, got))
                else:
                    total304 += 1
                size += amount
                spans.append((sent, got))
                last_end = got
                last = after
            for actor in range(n) if shared else [i]:
                log = row["applied"][actor]
                self.assertEqual(len(log), len(path))
                self.assertEqual(log, sorted(log))
                for (entry, at), (revision, got) in zip(log, path, strict=True):
                    self.assertEqual(entry, revision)
                    self.assertGreaterEqual(at, got)
        self.assertEqual(stats["get"], len(spans))
        self.assertEqual(stats["response_304"], total304)
        self.assertEqual(stats["bytes"], size)
        self.assertEqual(stats["through_us"], max(b for _, b in spans))
        self.assertEqual(stats["roundtrip_us"], percentiles(b - a for a, b in spans))
        self.assertEqual(len(row["server"]), len(spans))
        for key, intervals in (("server", row["server"]), ("client", spans)):
            self.assertTrue(all(a <= b for a, b in intervals))
            self.assertEqual(stats[key + "_us"], sum(b - a for a, b in intervals))
            self.assertEqual(stats["peak_" + key], active(intervals))
        for idx, key in enumerate(("changed", "cancelled"), 1):
            if quiet:
                self.assertNotIn(key, stats)
            else:
                test = percentiles(
                    timestamp - row["updates"][idx - 1]
                    for log in row["applied"]
                    for revision, timestamp in log
                    if revision == idx
                )
                self.assertEqual(stats[key], test)

    def test_every_call_and_receipt(self):
        for row in self.data["rows"]:
            with self.subTest(spec=row["spec"]):
                self.validate_run(row)

    def test_tampering(self):
        for path in (
            ("summary", "get"),
            ("summary", "server_us"),
            ("summary", "peak_server"),
            ("readers", 0, 0, 4),
            ("readers", 0, 0, 5),
            ("server", 0, 0),
            ("applied", 0, 0, 0),
        ):
            row = deepcopy(self.data["rows"][0])
            obj = row
            for step in path[:-1]:
                obj = obj[step]
            obj[path[-1]] += 1
            with self.assertRaises(AssertionError):
                self.validate_run(row)

    def test_touching_intervals_do_not_overlap(self):
        self.assertEqual(lab.peak([(1, 4), (4, 5), (1, 2), (3, 3)]), 2)
        self.assertEqual(lab.peak([]), 0)
        with self.assertRaises(ValueError):
            lab.peak([(9, 7)])
