"""Local append-only MCP checkpoints. Every file and child process is temporary."""

import hashlib
import json
import os
import sqlite3
import stat
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

from tools import offerwatch_renew_checkpoint as guard

ROOT = Path(__file__).resolve().parents[1]
HEADER = guard.public.calendar.HEADER + "\n"
# Both prices appear to be the same across registration and review.
EARLY = (
    HEADER + "A,10,11,150,80\nB,10,11,160,90\nA,20,21,150,150\nB,20,21,160,90\n"
).encode()
LATE = b"A,30,31,150,80\nB,30,31,160,90\n"
LATER = b"A,40,41,150,80\nB,40,41,160,160\n"
HOLD = (ValueError, OSError, TypeError, RuntimeError)
URI = guard.public.URI
STORE = "Sample.Store-1"
READ = {
    "method": "resources/read",
    "id": "read",
    "jsonrpc": "2.0",
    "params": {"uri": URI},
}


class Fixture(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.root = Path(home.name).resolve()
        self.csv = self.root / "공개.csv"
        self.csv.write_bytes(EARLY)
        self.folder = self.root / "private"
        self.folder.mkdir(mode=0o700)
        self.state = self.folder / "ledger #?.sqlite"
        self.args = (self.csv, self.state, STORE)

    def publish(self, blob):
        replacement = self.csv.with_suffix(".next")
        replacement.write_bytes(blob)
        replacement.replace(self.csv)

    def session(self):
        return guard.Session(*self.args)

    def row(self):
        with closing(sqlite3.connect(self.state)) as db:
            return db.execute("SELECT * FROM checkpoint").fetchall()

    def cli(self, cmd, data=b"", *, ok=True):
        p = subprocess.run(
            [
                sys.executable,
                "-B",
                "-S",
                "-m",
                "tools.offerwatch_renew_checkpoint",
                cmd,
                STORE,
                str(self.csv),
                str(self.state),
            ],
            cwd=ROOT,
            input=data,
            capture_output=True,
            timeout=8,
            check=False,
        )
        self.assertEqual(p.returncode, 0 if ok else 2, p.stderr)
        self.assertEqual(p.stderr, b"" if ok else b"hold\n")
        if not ok:
            self.assertEqual(p.stdout, b"")
        return p.stdout


class Creation(Fixture):
    def test_state_requires_explicit_single_creation(self):
        with self.assertRaises(HOLD):
            self.session()
        self.assertFalse(self.state.exists())
        guard.initialize(*self.args)
        self.assertEqual(
            self.row(),
            [(1, STORE, str(self.csv), len(EARLY), hashlib.sha256(EARLY).digest())],
        )
        self.assertEqual(stat.S_IMODE(self.state.stat().st_mode), 0o600)
        original = self.state.read_bytes()
        with self.assertRaises(FileExistsError):
            guard.initialize(*self.args)
        self.assertEqual(self.state.read_bytes(), original)

    def test_concurrent_initializers_cannot_replace_the_winner(self):
        barrier = Barrier(4, timeout=5)

        def run(_):
            barrier.wait()
            try:
                guard.initialize(*self.args)
                return 1
            except HOLD:
                return 0

        with ThreadPoolExecutor(max_workers=4) as workers:
            self.assertEqual(sum(workers.map(run, range(4))), 1)
        self.assertEqual(self.session().scope, EARLY)

    def test_malformed_first_panel_cannot_anchor_anything(self):
        for bad in [
            EARLY[:-1],
            EARLY[:20],
            EARLY + LATE.splitlines(keepends=True)[0],
            EARLY.replace(b",80\n", b",200\n"),
            EARLY + EARLY,
        ]:
            self.publish(bad)
            with self.assertRaises(HOLD):
                guard.initialize(*self.args)
            self.assertFalse(self.state.exists())

    def test_private_location_and_aliases(self):
        self.folder.chmod(0o755)
        with self.assertRaises(HOLD):
            guard.initialize(*self.args)
        self.folder.chmod(0o700)
        link = self.root / "shortcut"
        link.symlink_to(self.folder, target_is_directory=True)
        with self.assertRaises(HOLD):
            guard.initialize(self.csv, link / self.state.name, STORE)
        sidecar = Path(str(self.state) + "-journal")
        sidecar.write_bytes(EARLY)
        with self.assertRaises(HOLD):
            guard.initialize(sidecar, self.state, STORE)
        with self.assertRaises(HOLD):
            guard.initialize(*self.args)
        self.assertFalse(self.state.exists())

    def test_empty_or_damaged_state_is_not_replaced(self):
        for bad in [b"", b"unavailable"]:
            self.state.write_bytes(bad)
            self.state.chmod(0o600)
            with self.assertRaises(HOLD):
                self.session()
            self.assertEqual(self.state.read_bytes(), bad)
            with self.assertRaises(HOLD):
                guard.initialize(*self.args)

    def test_process_restart_and_rollback(self):
        initialize = {
            "jsonrpc": "2.0",
            "method": "initialize",
            "id": 1,
            "params": {
                "protocolVersion": guard.protocol.LEGACY,
                "clientInfo": {"name": "test", "version": "1"},
                "capabilities": {},
            },
        }
        ready = {"jsonrpc": "2.0", "method": "notifications/initialized"}
        data = "".join(
            json.dumps(msg) + "\n" for msg in (initialize, ready, READ)
        ).encode()
        self.cli("mcp", data, ok=False)
        self.assertEqual(self.cli("init"), b"")
        self.cli("init", ok=False)
        self.publish(EARLY + LATE)
        response = self.cli("mcp", data)
        self.assertNotIn(os.fsencode(self.state), response)
        self.assertNotIn(STORE.encode(), response)
        body = json.loads(response.splitlines()[1])["result"]["contents"]
        self.assertEqual(
            body,
            [
                {
                    "uri": URI,
                    "mimeType": "application/json",
                    "text": guard.public.calendar.pack(EARLY + LATE).decode(),
                }
            ],
        )
        self.publish(EARLY)
        self.cli("mcp", data, ok=False)
        self.publish(EARLY + LATE)
        self.assertEqual(response, self.cli("mcp", data))


class Continuity(Fixture):
    def setUp(self):
        super().setUp()
        guard.initialize(*self.args)

    def test_changed_price_can_reverse_the_entire_watch(self):
        self.publish(EARLY + LATE)
        known = self.session()

        def candidates(text):
            return guard.public.calendar.inspect(text.encode(), 11, 30)["check"]

        self.assertEqual(candidates(known.text), ["A"])
        rewrite = (
            EARLY.replace(b"150,150\n", b"150,80\n").replace(
                b"21,160,90\n", b"21,160,160\n"
            )
            + LATE
        )
        self.publish(rewrite)
        self.assertEqual(candidates(guard.public.Session(self.csv).text), ["B"])
        with self.assertRaises(HOLD):
            self.session()
        with self.assertRaises(HOLD):
            known.read()
        self.publish(EARLY + LATE + LATER)
        self.assertEqual(
            self.session().text,
            guard.public.calendar.pack(EARLY + LATE + LATER).decode(),
        )

    def test_old_rows_stay_pinned_even_when_packet_is_identical(self):
        self.publish(EARLY + LATE)
        current = self.session()
        accepted = self.row()
        revised = (EARLY + LATE).replace(b"10,11,150,80", b"10,11,150,79")
        self.assertEqual(guard.public.calendar.pack(revised).decode(), current.text)
        for bad in [
            revised,
            revised + LATER,
            EARLY,
            (EARLY + LATE).replace(b"\n", b"\r\n"),
            b"\xef\xbb\xbf" + EARLY + LATE,
        ]:
            self.publish(bad)
            with self.assertRaises(HOLD):
                self.session()
            self.assertEqual(self.row(), accepted)

    def test_failed_append_keeps_latest_valid_state_and_retries(self):
        s = self.session()
        s.listeners[None] = 21
        s.phase = "ready"
        for bad in [
            EARLY + LATE[:-1],
            EARLY + LATE.splitlines(keepends=True)[0],
            EARLY + LATE.replace(b"B,", b"C,"),
        ]:
            self.publish(bad)
            self.assertEqual(s.updates(), [])
            self.assertEqual(s.handle(READ)["error"]["code"], -32603)
            self.assertEqual(s.scope, EARLY)
            self.assertEqual(self.row()[0][3], len(EARLY))
        self.publish(EARLY + LATE)
        s.read()
        self.assertEqual(
            s.updates(),
            [guard.protocol.notice("notifications/resources/updated", None, uri=URI)],
        )
        self.assertEqual(s.updates(), [])

    def test_another_session_can_move_the_checkpoint_forward(self):
        early = self.session()
        self.publish(EARLY + LATE)
        self.session()
        self.publish(EARLY + LATE.replace(b",80\n", b",70\n") + LATER)
        with self.assertRaises(HOLD):
            early.read()
        self.publish(EARLY + LATE + LATER)
        self.assertEqual(early.read(), self.session().read())

    def test_publisher_race_rolls_back_before_commit(self):
        s = self.session()
        self.publish(EARLY + LATE)
        original = guard.public.calendar.pack

        def race(data):
            packet = original(data)
            self.publish(EARLY + LATE + LATER)
            return packet

        with (
            patch.object(guard.public.calendar, "pack", side_effect=race),
            self.assertRaises(HOLD),
        ):
            s.read()
        self.assertEqual(self.row()[0][3], len(EARLY))
        self.assertEqual(s.scope, EARLY)
        self.assertEqual(s.read(), original(EARLY + LATE + LATER).decode())

    def test_no_event_on_inaccessible_or_replaced_state(self):
        s = self.session()
        s.listeners[7] = 21
        self.publish(EARLY + LATE)
        s.read()
        self.state.chmod(0o644)
        self.assertEqual(s.updates(), [])
        with self.assertRaises(HOLD):
            s.read()
        self.state.chmod(0o600)
        self.assertEqual(
            s.updates(),
            [guard.protocol.notice("notifications/resources/updated", 7, uri=URI)],
        )
        self.publish(EARLY + LATE + LATER)
        replacement = self.state.with_suffix(".replacement")
        replacement.write_bytes(self.state.read_bytes())
        replacement.chmod(0o600)
        replacement.replace(self.state)
        self.assertEqual(s.updates(), [])
        with self.assertRaises(HOLD):
            s.read()

    def test_no_rebinding_or_duplicate_link(self):
        alias = self.root / "other.csv"
        alias.write_bytes(EARLY)
        with self.assertRaises(HOLD):
            guard.Session(alias, self.state, STORE)
        with self.assertRaises(HOLD):
            guard.Session(self.csv, self.state, "other")
        os.link(self.state, self.state.with_suffix(".copy"))
        with self.assertRaises(HOLD):
            self.session()

    def test_invalid_saved_row_halts_on_next_read(self):
        s = self.session()
        with closing(sqlite3.connect(self.state)) as db, db:
            db.execute("UPDATE checkpoint SET digest = zeroblob(32)")
        with self.assertRaises(HOLD):
            s.read()
        with self.assertRaises(HOLD):
            self.session()
