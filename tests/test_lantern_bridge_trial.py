"""Independent timeline, same-second alerts and gated replay."""

import itertools
import sqlite3
import unittest
from contextlib import closing
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from optional import lantern_bridge_clock as clock
from optional import lantern_bridge_trial as lab
from tools import lantern_bridge as host
from tools import lantern_bridge_agent as gate

SAMPLE = lab.ROOT / "examples/lantern/bridge.csv"


class Clock(unittest.TestCase):
    def test_check(self):
        doc = clock.load()
        self.assertEqual(
            clock.check(doc),
            {"coincident": 45, "later": 55, "duplicates": 45, "new_after_restore": 100},
        )
        doc["rows"][0][2][0][0] += 1
        with self.assertRaises(ValueError):
            clock.check(doc)

    def test_no_extra_check_for_coincident_records(self):
        for r, d, events in clock.load()["rows"]:
            with closing(sqlite3.connect(":memory:")) as db:
                gate.open_watch(
                    db,
                    "tea",
                    f"start_ms,end_ms\n{r + d},{r + d + 5000}\n{r + d + 7000},{r + d + 10000}\n",
                    now=r,
                    baseline=10000,
                    ceiling=9500,
                )
                calls = []
                for evt, x in zip(events[1:], (0, 1500, 3000, 5000, 7000), strict=True):
                    if evt[2]:
                        t = r + d + x
                        if gate.claim(
                            db,
                            "tea",
                            now=t + 10,
                            observed=t,
                            price=evt[1],
                            fresh=True,
                            permitted=True,
                        ):
                            calls.append(x)
                self.assertEqual(calls, [0, 7000])

    def test_authority_boundaries(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "private.sqlite"
            with closing(sqlite3.connect(path)) as db:
                gate.open_watch(
                    db,
                    "tea",
                    "start_ms,end_ms\n100,6100\n500,7200\n10000,12000",
                    now=1,
                    baseline=10000,
                    ceiling=9500,
                )

            def run(key="tea", **args):
                opts = {
                    "price": 9000,
                    "permitted": True,
                    "fresh": True,
                    "observed": 100,
                    "now": 120,
                }
                with closing(sqlite3.connect(path)) as db:
                    return gate.claim(db, key, **(opts | args))

            with self.assertRaises(ValueError):
                run("other")
            self.assertFalse(run(observed=99))
            self.assertFalse(run(price=9501))
            self.assertFalse(run(fresh=1))
            self.assertTrue(run())
            self.assertFalse(run())
            self.assertFalse(run(now=501, observed=501))
            with self.assertRaises(ValueError):
                run(now=500)
            self.assertFalse(run(now=10000, observed=7000))
            self.assertFalse(run(now=10001, permitted=False))
            self.assertFalse(run(now=10002, observed=10001))

    def test_expiry(self):
        for sent in (499, 500, 501):
            with closing(sqlite3.connect(":memory:")) as db:
                gate.open_watch(
                    db,
                    "tea",
                    "start_ms,end_ms\n100,1000",
                    now=1,
                    baseline=10000,
                    ceiling=9500,
                )
                self.assertEqual(
                    gate.claim(
                        db,
                        "tea",
                        now=sent,
                        observed=sent,
                        price=9500,
                        permitted=True,
                        fresh=True,
                    ),
                    sent < 500,
                )


class Timetable(unittest.TestCase):
    def test_calendar(self):
        tasks = host.plan(SAMPLE.read_text())
        self.assertEqual(len(tasks), 12)
        self.assertEqual(
            [task["start"] - 6000 * i for i, task in enumerate(tasks)], list(lab.DELAYS)
        )
        for d, c, span, gap in itertools.product(
            (0, 4, 30), (1, 4, 50), range(1, 30), range(1, 40)
        ):
            s = f"start_ms,end_ms\n0,{span}\n{span + gap},200"
            a, _b = host.plan(s, delay=d, reading=c, display=10)
            self.assertEqual(a["observe"] is not None, span > d + c + 10)
            self.assertEqual(a["restore"] is not None, gap > d + c)

    def test_contiguous(self):
        with self.assertRaises(ValueError):
            gate.ordered_windows("start_ms,end_ms\n0,10\n5,7\n1,6")
        self.assertEqual(
            gate.ordered_windows("start_ms,end_ms\r\n0,10\r\n1,6\r\n5,7\r\n"),
            ((0, 10),),
        )
        self.assertEqual(
            host.windows("start_ms,end_ms\n1,6\n4,7\n7,8\n9,10"), ((1, 8), (9, 10))
        )
        for s in (
            "0,0",
            "1,3\n0,1",
            "2,1",
            "a,21",
            "0,9007199254740992",
            "0,1\n\n",
            "00,2",
            "1,2,3",
            "",
        ):
            with self.assertRaises(ValueError):
                host.windows("start_ms,end_ms\n" + s)

    def test_receipts(self):
        for again in (False, True):
            scores = lab.summary(lab.check(lab.load(again)))
            for fmt in ("json", "html"):
                for policy, db, episodes, dup in (
                    ("cache", 0, 0, 0),
                    ("timer", 9, 6, 0),
                    ("open", 1 if again else 2, 1 if again else 2, 0),
                    ("twice", 1 if again else 2, 1, 0 if again else 1),
                    ("edges", 12, 12, 0),
                ):
                    s = scores[fmt + "_" + policy]
                    self.assertEqual(
                        (s["db"], s["success"], s["duplicate"]), (db, episodes, dup)
                    )
                    self.assertEqual(
                        s["origin"],
                        0 if policy == "cache" else 12 if policy == "open" else 24,
                    )

    def test_wrong_evidence(self):
        source = lab.load()
        for field in (
            "clock",
            "current",
            "title",
            "signal",
            "audience",
            "origin",
            "trace",
            "format",
        ):
            doc = deepcopy(source)
            a = next(
                r for r in doc["rounds"][0] if r["key"] == "json_edges" and r["title"]
            )
            if field == "clock":
                a["sent"] = 1
            if field == "current":
                a["current"] += 1
            if field == "title":
                a["title"] = "other"
            if field == "signal":
                a["notified"] = False
            if field == "audience":
                a["key"] = "html_edges"
            if field == "origin":
                a["requests"][0][1] += 1
            if field == "trace":
                doc["screen"]["rows"][0]["samples"][0][0] = 1
            if field == "format":
                doc["sources"].clear()
            with self.assertRaises(ValueError):
                lab.check(doc)
