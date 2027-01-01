"""Replay recorded timings on temporary local brokers, excluding shop and OS calls."""

import json
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from optional import scarcity_invite_check as audit
from optional import scarcity_replay as replay
from optional.woo import scarcity_invite as probe
from tools.scarcity_page import PAGE, render


class Clock:
    def __init__(self, rows):
        self.rows = iter(rows)
        self.now = 0

    def batch(self, ask, pool, start, prior, sessions):
        count = len(prior)
        selected = [deepcopy(next(self.rows)) for _ in prior]
        for row in selected:
            offset = self.now - row["calls"][0][1]
            for call in row["calls"]:
                call[1] += offset
                call[2] += offset
        begin = self.now
        self.now = max(r["calls"][-1][2] for r in selected)
        return {
            "begin": begin,
            "done": self.now,
            "rows": selected,
            "unique": [count] * 3,
        }, None


class Replay(unittest.TestCase):
    def test_source_and_inputs(self):
        self.assertEqual(PAGE.read_text(), render())
        self.assertEqual(json.loads(replay.DEST.read_text()), replay.evaluate())

    def test_real_broker_with_archived_carts_and_simulated_time(self):
        data = replay.evaluate()
        source = audit.base.read()["waves"][0]["fresh"]["rows"]
        with TemporaryDirectory() as tmp:
            for place in (*probe.POSITIONS, 23, 24, 101):
                for mode in probe.MODES:
                    clock = Clock(source)
                    db = Path(tmp) / f"{place}-{mode}.sqlite"
                    with (
                        patch.object(probe.lab, "ms", lambda clock=clock: clock.now),
                        patch.object(probe.lab, "batch", clock.batch),
                    ):
                        sample = probe.attempt(None, None, None, place, mode, db)
                    result = audit.attempt(sample, place, mode)
                    self.assertEqual(
                        [
                            *(result["winner"] or [0, 0]),
                            result["carts"],
                            result["allocated"],
                        ],
                        data["cases"]["5000"][mode][place - 1],
                    )

    def test_boundaries_and_priority(self):
        timers = [5, 2, 2] + [100] * 97
        self.assertEqual(replay.play(timers, 1, 5, "three"), [0, 0, 3, 3])
        self.assertEqual(replay.play(timers, 1, 6, "three"), [1, 5, 3, 3])
        self.assertEqual(replay.play(timers, 1, 5, "rolling"), [2, 2, 3, 3])
        self.assertEqual(replay.play(timers, 4, 3, "rolling"), [0, 0, 5, 5])

    def test_finiteness_and_strong_control(self):
        for deadline, arms in replay.evaluate()["cases"].items():
            self.assertEqual(
                [x[:3] for x in arms["all"]], [x[:3] for x in arms["rolling"]]
            )
            for method, rows in arms.items():
                self.assertEqual(len(rows), 101)
                for i, (winner, elapsed, started, allocated) in enumerate(rows, 1):
                    self.assertTrue(1 <= started <= allocated <= 100)
                    self.assertTrue(0 <= elapsed < int(deadline))
                    self.assertEqual(winner != 0, elapsed != 0)
                    if winner:
                        self.assertTrue(i <= winner <= started)
                    if method in ("three", "serial", "short", "sweep") and winner:
                        self.assertEqual(winner, i)
