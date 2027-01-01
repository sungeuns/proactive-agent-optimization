"""Wakes must survive a reopen, duplicate delivery, concurrent claims and withdrawal."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from tools import lantern_flare as gate


class Gate(TestCase):
    def test_schedules(self):
        for path, steps in (
            ("poll", [1, 3, 5]),
            ("queue", [2, 3]),
            ("queue_check", [2, 3]),
            ("edge", [4]),
            ("edge_check", [3, 4]),
        ):
            ticks = [
                gate.Tick(i, queued=i in (2, 3), expanded=i == 4) for i in range(1, 6)
            ]
            self.assertEqual([e.step for e in ticks if gate.due(path, e)], steps)
            self.assertFalse(gate.due(path, gate.Tick(3, True, True, False)))

    def test_competing_notifications_have_one_winner(self):
        with TemporaryDirectory() as t:

            def run(i):
                with closing(sqlite3.connect(Path(t) / "state.db")) as db:
                    return gate.claim(db, "edge_check", gate.Tick(i, expanded=True))

            with ThreadPoolExecutor(6) as pool:
                self.assertEqual(sum(pool.map(run, [3] * 12)), 1)
            self.assertFalse(run(2))
            self.assertTrue(run(4))
            with closing(sqlite3.connect(Path(t) / "state.db")) as db:
                gate.stop(db)
            self.assertFalse(run(5))

    def test_old_revocation_closes_reopened_watch(self):
        with closing(sqlite3.connect(":memory:")) as db:
            self.assertTrue(gate.claim(db, "queue", gate.Tick(2, True)))
            self.assertFalse(gate.claim(db, "queue", gate.Tick(1, permitted=False)))
            self.assertFalse(gate.claim(db, "queue", gate.Tick(3, True)))
            with self.assertRaises(ValueError):
                gate.claim(db, "edge", gate.Tick(4, expanded=True))

    def test_bad_signal(self):
        for t in (
            None,
            {},
            gate.Tick(6),
            gate.Tick(True),
            gate.Tick(0),
            gate.Tick(1, 1),
            gate.Tick(2, expanded=[]),
            gate.Tick(1, permitted="yes"),
        ):
            with self.assertRaises(ValueError):
                gate.due("poll", t)
        with self.assertRaises(ValueError):
            gate.due("queue_backfill", gate.Tick(1))
