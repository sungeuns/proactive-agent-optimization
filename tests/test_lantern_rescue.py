"""Mutate the cross-checked merchant, agent, and display evidence separately."""

import sqlite3
import unittest
from contextlib import closing
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from optional import lantern_rescue as f
from tools import lantern_rescue as gate

NOW = 1798400000000


class Timer(unittest.TestCase):
    def test_pair(self):
        for k, s in (("html", gate.HTML.format(at=NOW)), ("json", gate.JSON % NOW)):
            self.assertEqual(gate.separate("offer\n" + s, k), ("offer", NOW))
            self.assertEqual(gate.separate("offer", k), ("offer", None))
            with self.assertRaises(ValueError):
                gate.separate("offer\n" + s + "\n" + s, k)
            for v in (
                "",
                s + "x",
                s.replace(str(NOW), "-1"),
                s.replace(str(NOW), "true"),
            ):
                self.assertIsNone(gate.separate("offer\n" + v, k)[1])
            with self.assertRaises(ValueError):
                gate.separate("z" * 32769, k)

    def test_time_and_policy(self):
        for path in gate.PATHS:
            for n in (NOW - 1, NOW, NOW + 4401, True, "1", None):
                self.assertEqual(
                    gate.choose(path, NOW, NOW + 5000, NOW + 3000, n),
                    None if path == "live" else NOW + 3000,
                )
            wanted = (
                None
                if path == "live"
                else NOW + (4400 if path in ("plan", "both") else 3000)
            )
            self.assertEqual(
                gate.choose(path, NOW, NOW + 5000, NOW + 3000, NOW + 4400), wanted
            )
        for bad in ("bad", True, 0, NOW, NOW + 4401):
            with self.assertRaises(ValueError):
                gate.choose("plan", NOW, NOW + 5000, bad, None)
        with self.assertRaises(ValueError):
            gate.choose("another", NOW, NOW + 5000, NOW + 3000, None)

    def test_restart_duplicates_and_revoke(self):
        for path in gate.PATHS:
            with TemporaryDirectory() as tmp:
                file = Path(tmp) / "db"
                with closing(sqlite3.connect(file)) as db:
                    gate.enroll(
                        db,
                        path,
                        now=NOW,
                        fixed=NOW + 3000,
                        advice=NOW + 1800,
                        until=NOW + 5000,
                    )

                def wake(t, file=file, path=path, **flags):
                    with closing(sqlite3.connect(file)) as db:
                        kw = {
                            "direct": False,
                            "replay": False,
                            "permitted": True,
                        } | flags
                        return gate.claim(db, path, now=NOW + t, **kw)

                self.assertEqual(wake(500, replay=True), path in ("retry", "both"))
                self.assertFalse(wake(500, direct=True))
                self.assertTrue(wake(600, direct=True, replay=True))
                self.assertFalse(wake(599, direct=True))
                self.assertEqual(wake(2000), path in ("plan", "both"))
                self.assertEqual(wake(3200), path in ("fixed", "retry"))
                self.assertFalse(wake(3201))
                self.assertFalse(wake(3000, permitted=False))
                self.assertFalse(wake(4300, direct=True))
                with self.assertRaises(ValueError):
                    wake(4301, permitted=1)

    def test_expired_and_scope(self):
        with closing(sqlite3.connect(":memory:")) as db:
            kw = {"now": NOW, "fixed": NOW + 400, "advice": None, "until": NOW + 1000}
            gate.enroll(db, "fixed", **kw)
            with self.assertRaises(sqlite3.OperationalError):
                gate.enroll(db, "fixed", **kw)
            args = {"now": NOW + 401, "direct": True, "replay": True, "permitted": True}
            with self.assertRaises(ValueError):
                gate.claim(db, "live", **args)
            self.assertFalse(gate.claim(db, "fixed", **args))
            args["now"] -= 1
            self.assertFalse(gate.claim(db, "fixed", **args))


class Recovery(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = f.load()
        cls.data = f.check(cls.doc)

    def test_counts(self):
        summary = f.summary(self.data)
        for fmt in ("html", "json"):
            self.assertEqual(
                [
                    (summary[fmt + "_" + k]["displays"], summary[fmt + "_" + k]["http"])
                    for k in f.PATHS
                ],
                [(3, 27), (5, 43), (7, 49), (7, 50), (9, 55)],
            )
        self.assertEqual(
            f.timing(self.doc)["events"], {"delivered": 4, "lost": 5, "suppressed": 1}
        )
        self.assertEqual(
            f.alternatives(self.data)["both"][2],
            (7, ["end", "gap", "stale"], ["delayed"]),
        )

    def test_control(self):
        for k in f.MODES:
            for case in ("cancel", "revoked", "early", "unscheduled"):
                self.assertIsNone(self.data[case][k]["display"])
            self.assertFalse(self.data["revoked"][k]["wake"])
            self.assertEqual(self.data["lostack"][k]["wake"], [1])

    def change(self, kind, where, new):
        doc = deepcopy(self.doc)
        obj = doc["rows"][list(f.SCHEDULE).index(kind)]
        *mid, last = where.split(".")
        for k in mid:
            obj = obj[int(k) if k.isdigit() else k]
        obj[int(last) if last.isdigit() else last] = new
        with self.subTest(case=kind, path=where), self.assertRaises(RuntimeError):
            f.check(doc)

    def test_origin(self):
        self.change("gap", "plan.at", NOW)
        self.change("gap", "baseline.html_plan.timer", NOW)
        self.change("gap", "baseline.json_plan.reads.0.data.content.rendered", "")
        self.change("early", "baseline.html_fixed.timer", None)
        self.change("stale", "rounds.1.signal.job", 0)
        self.change("stale", "rounds.2.worker.events.0.status", "delivered")
        self.change("gap", "rounds.1.worker.events.0.stamp", NOW)
        self.change("normal", "rounds.2.signal.ack", False)
        self.change("rescue", "rounds.3.worker.state", "failed")

    def test_consumers(self):
        self.change("surprise", "rounds.0.tick.replay", False)
        self.change("revoked", "rounds.1.tick.permitted", True)
        self.change("late", "rounds.3.arms.json_both.cart.after.totals.3", 297701)
        self.change("gap", "rounds.1.lanes.html_both.ms", 499)
        self.change("delayed", "rounds.2.arms.json_plan.reads", [{}])
        self.change("stale", "rounds.1.probe.after.lines.0.2", 3)
        self.change("lostack", "rounds.0.arms.html_retry.repeat", "ready")
        self.change("gap", "rounds.1.lanes.json_both.samples.0.1", "other")
        self.change("end", "rounds.4.edit.start", NOW)
