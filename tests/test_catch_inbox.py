"""Atomic observation/review commit and the limits of one local take."""

import io
import sqlite3
import subprocess
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest.mock import patch

from tools import offerwatch_catch_inbox as inbox
from tools.offerwatch_catch_inbox import client, handle, view

ROOT = Path(__file__).resolve().parents[1]


def packet(mode="run", prices=(120, 90)):
    return client.publish(
        mode, "Store", [(t, {"A": v} if v else {}) for t, v in enumerate(prices, 1)]
    )


class Inbox(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "watch.db"
        self.user = {
            "mode": "run",
            "series": "Store",
            "sku": "A",
            "wait": True,
            "cap": 100,
            "stop": 20000,
        }
        self.expected = view("review", observed=2, over_at=1, total=90)

    def start(self, mode="run", price=120):
        result = handle(
            self.path, "init", 1, 1, packet(mode, (price,)), self.user | {"mode": mode}
        )
        self.assertEqual(result, view("stored"))

    def ready(self):
        self.start()
        self.assertEqual(handle(self.path, "sync", 2, 2, packet()), view("stored"))

    def state(self):
        with closing(sqlite3.connect(self.path)) as db:
            return client.decode(db.execute("SELECT state FROM inbox").fetchone()[0])

    def test_exit_after_commit_before_receipt(self):
        # The receiver exits without writing any reply to its parent.
        script = (
            "import os,sys\n"
            "from tools.offerwatch_catch_inbox import handle,view\n"
            "v=handle(sys.argv[1], 'sync', 2, 2, sys.stdin.buffer.read())\n"
            "os._exit(71 if v==view('stored') else 72)\n"
        )
        for mode in client.MODES:
            self.path = self.path.with_name(mode + ".db")
            self.start(mode)
            body = packet(mode)
            done = subprocess.run(
                [sys.executable, "-B", "-S", "-c", script, str(self.path)],
                cwd=ROOT,
                capture_output=True,
                input=body,
                timeout=10,
                check=False,
            )
            self.assertEqual(
                (done.returncode, done.stdout, done.stderr), (71, b"", b"")
            )
            self.assertEqual(handle(self.path, "sync", 3, 2, body), view("replay"))
            self.assertEqual(handle(self.path, "take", 3, 2), self.expected)
            self.assertEqual(handle(self.path, "sync", 3, 2, body), view("replay"))
            self.assertEqual(handle(self.path, "take", 4, 2), view("empty"))
            self.assertIsNone(self.state()["pending"])

    def test_exit_before_commit_rolls_back_and_after_take_cannot_redeliver(self):
        self.start()
        # Run the same command in another process. Exit after SQLite's UPDATE
        # but before committing, then repeat with a committed take.
        script = """
import os, sqlite3, sys
from tools.offerwatch_catch_inbox import client, handle, view

class Aborted(sqlite3.Connection):
    def __exit__(self, kind, value, trace):
        if kind is None and self.total_changes == 1:
            os._exit(81)
        return super().__exit__(kind, value, trace)

path, mode = sys.argv[1:]
if mode == "sync":
    client.connect = lambda p: sqlite3.connect(p, factory=Aborted)
    handle(path, "sync", 2, 2, sys.stdin.buffer.read())
else:
    ticket = handle(path, "take", 2, 2)
    if ticket == view("review", observed=2, over_at=1, total=90):
        os._exit(82)
"""

        def crash(op, expected):
            completed = subprocess.run(
                [sys.executable, "-B", "-S", "-c", script, str(self.path), op],
                input=packet(),
                capture_output=True,
                cwd=ROOT,
                timeout=10,
                check=False,
            )
            self.assertEqual(completed.returncode, expected, completed.stderr)

        prior = self.state()
        crash("sync", 81)
        self.assertEqual(self.state(), prior)
        self.assertEqual(handle(self.path, "sync", 2, 2, packet()), view("stored"))
        crash("take", 82)
        self.assertEqual(handle(self.path, "sync", 2, 2, packet()), view("replay"))
        self.assertEqual(handle(self.path, "take", 2, 2), view("empty"))

    def test_overlap_and_gap_keep_private_receipts_indistinguishable(self):
        for mode in client.MODES:
            self.path = self.path.with_name(mode + ".db")
            self.start(mode, 90)
            same = packet(mode, (90, 120, 90))
            self.assertEqual(handle(self.path, "sync", 3, 3, same), view("stored"))
            want = (
                view("review", over_at=2, observed=3, total=90)
                if mode == "run"
                else view("empty")
            )
            self.assertEqual(handle(self.path, "take", 3, 3), want)
            self.assertEqual(
                handle(self.path, "sync", 4, 4, packet(mode, (90, 120, 90, 0))),
                view("stored"),
            )
            self.assertEqual(handle(self.path, "take", 4, 4), view("empty"))

    def test_stale_wrong_and_backdated_inputs_cannot_clear_pending(self):
        self.ready()
        self.assertEqual(handle(self.path, "sync", 4, 2, packet()), view("replay"))
        inputs = [
            ("sync", 5, 1, packet(prices=(120,))),
            ("sync", 5, 2, packet() + b" "),
            ("sync", 5, 2, packet("json")),
            ("sync", 3, 2, packet(prices=(120, 80))),
            ("sync", 5, 3, packet(prices=(110, 90, 85))),
            ("take", 5, 3),
            ("take", 5, 1),
            ("take", 3, 2),
            ("take", 4, 2, b"foo"),
            ("sync", 4, 2, None),
            ("take", True, 2),
            ("take", 5, True),
            ("withdraw", 1),
        ]
        for op in inputs:
            with self.subTest(op=op[0]), self.assertRaises(ValueError):
                handle(self.path, *op)
        self.assertEqual(handle(self.path, "take", 5, 2), self.expected)

    def test_valid_disagreement_closes_in_one_transaction(self):
        self.ready()
        self.assertEqual(
            handle(self.path, "sync", 2, 2, packet(prices=(120, 80))), view("conflict")
        )
        self.assertEqual(self.state(), {"closed": "conflict"})
        self.assertEqual(handle(self.path, "take", 2, 2), view("conflict"))
        self.assertEqual(
            handle(self.path, "sync", 3, 3, packet(prices=(120, 90, 140))),
            view("conflict"),
        )

    def test_new_observation_replaces_unconsumed_candidate(self):
        self.ready()
        handle(self.path, "sync", 3, 3, packet(prices=(120, 90, 95)))
        self.assertEqual(handle(self.path, "take", 3, 3), view("empty"))
        handle(self.path, "sync", 5, 5, packet(prices=(120, 90, 95, 101, 100)))
        self.assertEqual(
            handle(self.path, "take", 5, 5),
            view("review", observed=5, over_at=4, total=100),
        )

    def race(self, ops):
        barrier = Barrier(len(ops), timeout=10)

        def action(op):
            barrier.wait()
            return handle(self.path, *op)

        with ThreadPoolExecutor(max_workers=len(ops)) as pool:
            return list(pool.map(action, ops))

    def test_multiple_workers_share_single_ticket(self):
        self.start()
        self.assertCountEqual(
            self.race([("sync", 2, 2, packet())] * 6),
            [view("stored")] + [view("replay")] * 5,
        )
        self.assertCountEqual(
            self.race([("take", 2, 2)] * 6), [self.expected] + [view("empty")] * 5
        )

    def test_concurrent_withdrawal_never_reopens(self):
        self.ready()
        taken, receipt, closed = self.race(
            [("take", 2, 2), ("sync", 2, 2, packet()), ("withdraw",)]
        )
        self.assertIn(taken, (self.expected, view("withdrawn")))
        self.assertIn(receipt, (view("replay"), view("withdrawn")))
        self.assertEqual(closed, view("withdrawn"))
        self.assertEqual(self.state(), {"closed": "withdrawn"})
        self.assertEqual(handle(self.path, "take", 2, 2), view("withdrawn"))
        self.assertEqual(handle(self.path, "sync", 2, 2, packet()), view("withdrawn"))

    def test_expiration_and_original_evidence_age(self):
        self.ready()
        self.assertEqual(handle(self.path, "take", 1 + client.AGE, 2), self.expected)
        self.path = self.path.with_name("aged.db")
        self.ready()
        self.assertEqual(
            handle(self.path, "sync", 2 + client.AGE, 2, packet()), view("replay")
        )
        self.assertEqual(handle(self.path, "take", 2 + client.AGE, 2), view("empty"))
        self.path = self.path.with_name("expired.db")
        self.user["stop"] = 3
        self.ready()
        self.assertEqual(handle(self.path, "take", 3, 2), view("expired"))
        self.assertEqual(self.state(), {"closed": "expired"})
        self.assertEqual(handle(self.path, "sync", 2, 2, packet()), view("expired"))

    def test_wait_and_missed(self):
        self.start(price=0)
        self.assertEqual(
            handle(self.path, "sync", 2, 2, packet(prices=(0, 90))), view("stored")
        )
        self.assertEqual(handle(self.path, "take", 2, 2), view("empty"))
        self.path = self.path.with_name("missed.db")
        self.user["wait"] = False
        self.start(price=0)
        self.assertEqual(handle(self.path, "take", 2, 1), view("missed"))

    def test_private_database_and_invalid_state(self):
        self.ready()
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.path.chmod(0o644)
        with self.assertRaises(ValueError):
            handle(self.path, "take", 2, 2)
        self.path.chmod(0o600)
        alias = self.path.with_name("alias")
        alias.symlink_to(self.path)
        with self.assertRaises(ValueError):
            handle(alias, "take", 2, 2)
        link = self.path.with_name("hardlink")
        link.hardlink_to(self.path)
        with self.assertRaises(ValueError):
            handle(self.path, "take", 2, 2)
        link.unlink()
        state = self.state()
        with closing(sqlite3.connect(self.path)) as db:
            for body in (
                client.encode(
                    state | {"pending": self.expected | {"may_display": True}}
                ),
                client.encode(state | {"pending": self.expected | {"total": 99}}),
                client.encode(state | {"clock": True}),
                b"{" * 80,
                b"0" * 4097,
            ):
                db.execute("UPDATE inbox SET state=?", (body,))
                db.commit()
                with self.assertRaises(ValueError):
                    handle(self.path, "take", 2, 2)

    def test_cli(self):
        path = str(self.path)
        config = self.path.with_name("options.json")
        config.write_bytes(client.encode(self.user))
        config.chmod(0o600)

        def command(args, body=b""):
            with patch.object(sys, "stdin", io.TextIOWrapper(io.BytesIO(body))):
                return inbox.main(args)

        init = ["init", path, str(config), "1", "1"]
        self.assertEqual(
            command(["publish", "run", "Store"], b'[[1,{"A":120}],[2,{"A":90}]]'),
            packet(),
        )
        for args in (
            [],
            ["sync"],
            ["take", path, "01", "2"],
            ["take", path, "2", "2", "2"],
        ):
            with self.assertRaises(ValueError):
                command(args)
        config.chmod(0o644)
        with self.assertRaises(ValueError):
            command(init, packet(prices=(120,)))
        config.chmod(0o600)
        self.assertEqual(
            client.decode(command(init, packet(prices=(120,)))), view("stored")
        )
        self.assertEqual(
            client.decode(command(["sync", path, "2", "2"], packet())), view("stored")
        )
        self.assertEqual(
            client.decode(command(["take", path, "2", "3"])), self.expected
        )
        self.assertEqual(client.decode(command(["withdraw", path])), view("withdrawn"))
