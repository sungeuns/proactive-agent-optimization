"""Reopened state, late receipts, the evidence chain and captured card checks."""

import sqlite3
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from optional import catch_carry as screen
from optional import catch_carry_grid as grid
from tools import offerwatch_catch_carry as carry
from tools.lantern_latch_pulse_gap_window_overlap_run import publish

WATCH = {"series": "Shop", "sku": "P", "cap": 100, "stop": 20000}


def packet(start, values):
    board = [[start + i, {"P": v} if v else {}] for i, v in enumerate(values)]
    raw = publish("run", "Shop", board)
    t = board[-1][0]
    return ["sync", t, t, raw.decode()]


class Chain(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "watch.db"
        self.do(packet(1, [120]), WATCH)
        self.do(packet(1, [120, 99]))

    def do(self, event, watch=None):
        return carry.handle(self.path, event, watch)

    def test_late_replay_and_refresh(self):
        item = packet(2, [99, 91])
        self.do(item)
        self.assertEqual(self.do(item)["status"], "replay")
        self.do(packet(3, [91, 100]))
        reply = self.do(["peek", 4, 4])
        self.assertEqual(
            (reply["observed"], reply["total"], reply["over_at"]), (4, 100, 1)
        )
        with self.assertRaises(ValueError):
            self.do(["take", 5, 2])
        self.assertEqual(self.do(["peek", 10801, 4]), reply)
        self.assertEqual(self.do(["take", 10802, 4])["status"], "empty")

    def test_concurrent_consumption_and_receipt(self):
        self.do(packet(2, [99, 98]))
        with ThreadPoolExecutor(max_workers=8) as pool:
            responses = list(pool.map(self.do, [["take", 4, 3]] * 12))
        self.assertEqual([r["status"] for r in responses].count("review"), 1)
        self.assertEqual(
            self.do(["sync", 4, 3, packet(2, [99, 98])[3]])["status"], "replay"
        )
        self.do(packet(3, [98, 98]))
        self.assertEqual(self.do(["peek", 4, 4])["status"], "empty")
        self.do(packet(4, [98, 150, 100]))
        self.assertEqual(self.do(["take", 6, 6])["over_at"], 5)

    def test_missing_disjoint_or_changed_public_price(self):
        self.do(packet(2, [99, 0, 98]))
        self.assertEqual(self.do(["peek", 4, 4])["status"], "empty")
        self.do(packet(4, [98, 120, 99]))
        self.assertEqual(self.do(["peek", 6, 6])["over_at"], 5)
        self.do(packet(7, [99, 98]))
        self.assertEqual(self.do(["peek", 8, 8])["status"], "empty")
        self.assertEqual(self.do(packet(7, [99, 97]))["status"], "conflict")
        self.assertEqual(self.do(["withdraw"])["status"], "withdrawn")
        self.assertEqual(self.do(packet(8, [97, 88]))["status"], "withdrawn")

    def test_bad_input_or_action_never_clobbers(self):
        self.do(packet(2, [99, 98]))
        good = self.do(["peek", 3, 3])
        for event in (
            packet(3, [97, 98]),
            ["sync", 3, 3, "?"],
            ["sync", 3, 3, packet(2, [99, 98])[-1] + "\n"],
            ["peek", 2, 2],
            ["take", 3, 1],
            ["withdraw", 1],
        ):
            with self.assertRaises(ValueError):
                self.do(event)
            self.assertEqual(self.do(["peek", 3, 3]), good)
        with self.assertRaises(FileExistsError):
            self.do(packet(1, [120]), WATCH)
        with self.assertRaises(sqlite3.OperationalError):
            carry.inbox.handle(self.path, "take", 3, 3)
        self.assertEqual(self.do(["take", 3, 3]), good)

    def test_disabled_does_not_restore(self):
        self.do(packet(2, [99, 98]))
        self.assertEqual(self.do(["peek", 20000, 3])["status"], "expired")
        self.assertEqual(self.do(packet(3, [98, 89]))["status"], "expired")
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(
                db.execute("SELECT state FROM carry").fetchone()[0],
                b'{"closed":"expired"}',
            )

    def test_tamper_gap_or_future_invalid(self):
        self.do(packet(2, [99, 98]))
        with closing(sqlite3.connect(self.path)) as db:
            state = carry.decode(db.execute("SELECT state FROM carry").fetchone()[0])
        for change in (
            {"values": [98]},
            {"values": [120, 98]},
            {"start": 2},
            {"pending": state["pending"] | {"total": 99}},
            {"pending": state["pending"] | {"over_at": 2}},
            {"pending": state["pending"] | {"sent": True}},
        ):
            with self.assertRaises(ValueError):
                carry.pack(state | change)
        self.path.chmod(0o644)
        with self.assertRaises(ValueError):
            self.do(["take", 3, 3])

    def test_capture_audit_and_exhaustive_replay(self):
        doc = screen.read()
        result = screen.grade(doc)
        self.assertEqual(list(result["counts"].values()), [5, 5, 3, 6, 9, 9])
        self.assertEqual(sum(x["events"] for x in grid.read()["rows"].values()), 589824)
        row = doc["screen"]["rows"][0]
        row["frames"][0][1][0] = "99000"
        with self.assertRaises(ValueError):
            screen.grade(doc)

    def test_capture_audit_checks_second_receipt(self):
        doc = screen.read()
        doc["screen"]["rows"][1]["attempts"][1]["status"][-1] = "shown"
        with self.assertRaises(ValueError):
            screen.grade(doc)
