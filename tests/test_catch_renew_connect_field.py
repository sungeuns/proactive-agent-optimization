"""Offline portability, interval, and clock evidence checks for OfferWatch Connect."""

import itertools
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from optional import catch_renew_connect_field as study

app = study.agent
lab = study.lab
BASE = 1900000000


class Schedule(unittest.TestCase):
    def setUp(self):
        self.raw = lab.tsv(BASE, True)
        self.watch = lab.permissions(BASE, True)["P00"]
        self.row = app.connect.feed(self.raw)["P00"]
        self.now = BASE * 1000
        self.due = self.now + 29000
        self.c = lab.quote(BASE, "P00", self.due)

    def test_no_hidden_date(self):
        # A current sale with no explicit window cannot authorize a future timer.
        row = self.raw.splitlines()[1].split(b"\t")
        row[3] = b""
        raw = self.raw.splitlines()[0] + b"\n" + b"\t".join(row) + b"\n"
        self.assertEqual(app.connect.feed(raw)["P00"][1:4], (97000, None, None))
        self.assertEqual(app.schedule(raw, {"P00": self.watch}, self.now), [])

    def test_interval_boundaries(self):
        for delta, wait, expected in (
            (0, 0, True),
            (1, 0, False),
            (3000, 3000, True),
            (3001, 3000, False),
            (15000, None, True),
            (15001, None, False),
        ):
            t = self.due + delta
            plan = app.schedule(self.raw, {"P00": self.watch}, t, wait)
            self.assertEqual(plan, [(t, ["P00"])] if expected else [])

    def test_watch_and_seller_controls(self):
        watch = {
            "M03": self.watch,
            "M06": self.watch,
            "M07": self.watch,
            "unseen": self.watch,
            "P00": self.watch | {"enabled": False},
            "P01": self.watch | {"until": self.due + 1999},
            "P02": self.watch | {"prior": 100000},
            "P04": self.watch | {"limit": 99999},
            "P03": self.watch | {"until": self.due + 2000},
        }
        self.assertEqual(
            app.windows(self.raw, watch, self.now), {"P03": (self.due, self.due)}
        )
        self.assertFalse(app.active(self.row, self.watch, self.due - 1))
        self.assertTrue(app.active(self.row, self.watch, self.due))
        self.assertFalse(app.active(self.row, self.watch, self.due + 17000))

    def test_tampering_and_invalid_types(self):
        with self.assertRaises(ValueError):
            app.schedule(self.raw + self.raw.splitlines()[1] + b"\n", {}, self.now)
        for invalid in (
            {"enabled": 1},
            {"until": False},
            {"limit": 1.0},
            {"callback": "ask"},
        ):
            with self.assertRaises(ValueError):
                app.schedule(self.raw, {"P00": self.watch | invalid}, self.now)
        for invalid in (
            {"wait": True},
            {"wait": -1},
            {"reserve": 0},
            {"reserve": None},
        ):
            with self.assertRaises(ValueError):
                app.schedule(self.raw, {}, self.now, **invalid)

    def test_quote_binding_and_consent(self):
        for quote, expected in (
            ({}, "candidate"),
            ({"id": "P01"}, "hold"),
            ({"total": 100001}, "price"),
            ({"total": 99999}, "price"),
            ({"stock": False}, "stock"),
            ({"seen": self.due - 1}, "hold"),
            ({"seen": self.due + 5}, "hold"),
            ({"expires": self.due + 1}, "hold"),
        ):
            self.assertEqual(
                app.review(
                    "P00", self.row, self.watch, self.c | quote, self.due, self.due + 1
                ),
                expected,
            )
        for changed in ({"enabled": False}, {"until": self.due + 1}):
            self.assertEqual(
                app.review(
                    "P00",
                    self.row,
                    self.watch | changed,
                    self.c,
                    self.due,
                    self.due + 1,
                ),
                "closed",
            )
        for invalid in ({"total": True}, {"stock": 1}, {"extra": 0}):
            with self.assertRaises(ValueError):
                app.review(
                    "P00",
                    self.row,
                    self.watch,
                    self.c | invalid,
                    self.due,
                    self.due + 1,
                )

    def test_minimum_timers_exhaustive(self):
        # 1,941 distinct families of <=4 closed intervals over five clock ticks.
        points = range(1, 6)
        intervals = list(itertools.combinations_with_replacement(points, 2))
        possible = [
            choice for n in range(5) for choice in itertools.combinations(points, n)
        ]
        count = 0
        for n in range(5):
            for family in itertools.combinations(intervals, n):
                count += 1
                limits = dict(enumerate(family))
                best = next(
                    len(p)
                    for p in possible
                    if all(any(left <= t <= right for t in p) for left, right in family)
                )
                groups = app.combine(limits)
                self.assertEqual(len(groups), best)
                self.assertEqual(
                    sorted(k for t, ids in groups for k in ids), list(range(n))
                )
                for t, ids in groups:
                    self.assertEqual(t, max(limits[k][0] for k in ids))
                    self.assertLessEqual(t, min(limits[k][1] for k in ids))
        self.assertEqual(count, 1941)

    def test_three_portable_files(self):
        with tempfile.TemporaryDirectory() as d:
            for module in (app, app.connect, app.connect.source):
                shutil.copy(module.__file__, d)
            script = f"""
import json,sys
import catch_renew_connect_field_schedule as plan
print(json.dumps(plan.schedule(sys.stdin.buffer.read(),{{"P00":{self.watch!r}}},{self.now!r})))
"""
            data = subprocess.check_output(
                [sys.executable, "-B", "-S", "-E", "-c", script], cwd=d, input=self.raw
            )
            self.assertEqual(json.loads(data), [[self.due, ["P00"]]])


class LocalTimers(unittest.TestCase):
    def test_shorter_stock_or_later_handoff_cannot_add_hits(self):
        data = study.sensitivity(study.frozen())
        self.assertEqual([row[0] for row in data["hits"]["bounded"]], [36, 40, 44, 48])
        self.assertEqual(data["hits"]["second"][-1], [48, 48, 48, 48, 0])
        self.assertEqual(data["hits"]["bounded"][-1], [48, 48, 44, 44, 0])
        for matrix in data["hits"].values():
            for row in matrix:
                self.assertEqual(row, sorted(row, reverse=True))
                self.assertEqual(row[-1], 0)
            for column in zip(*matrix, strict=True):
                self.assertEqual(list(column), sorted(column))

    def test_frozen_counts(self):
        data = study.check()
        self.assertEqual(
            [data[k]["hits"] for k in lab.TREATMENTS], [48, 48, 48, 36, 42, 48, 4, 1]
        )
        self.assertEqual(
            [data[k]["jobs"] for k in lab.TREATMENTS], [64, 16, 4, 1, 4, 4, 6, 8]
        )
        self.assertEqual([data[k]["wrong"] for k in lab.TREATMENTS], [0] * 8)
        repeat = data["reuse"]
        self.assertEqual(
            [repeat[k]["edits"] for k in study.reuse.TREATMENTS], [50, 48, 48, 2, 2]
        )
        self.assertEqual(
            [repeat[k]["hits"] for k in study.reuse.TREATMENTS], [48, 48, 48, 48, 25]
        )

    def test_unsupported_attribution(self):
        tampered = study.frozen()
        tampered["run"]["calls"][0]["child"] += 10
        with self.assertRaises(ValueError):
            study.verify(tampered)

    def test_false_time_and_cart(self):
        tampered = study.frozen()
        call = next(
            c for c in tampered["run"]["calls"] if c["rows"][0][2] == "candidate"
        )
        call["rows"][0][3]["total"] += 1
        with self.assertRaises(ValueError):
            study.verify(tampered)
        call["rows"][0][3]["total"] -= 1
        call["rows"][0][1] = call["fired"] - 1
        with self.assertRaises(ValueError):
            study.verify(tampered)

    def test_event_mismatch(self):
        tampered = study.frozen(study.EXTRA, study.SECOND)
        tampered["run"]["events"].pop(0)
        with self.assertRaises(ValueError):
            study.verify_reuse(tampered)

    def test_duplicate_or_unbound_member(self):
        tampered = study.frozen(study.EXTRA, study.SECOND)
        call = next(c for c in tampered["run"]["calls"] if len(c["rows"]) == 2)
        call["rows"][0] = call["rows"][1]
        with self.assertRaises(ValueError):
            study.verify_reuse(tampered)

    def test_broken_hash(self):
        with self.assertRaises(ValueError):
            study.frozen(Path(__file__), study.PIN)
