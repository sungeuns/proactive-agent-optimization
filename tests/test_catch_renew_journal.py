"""Durable price publication compared with the full seller checkpoint."""

import copy
import json
import os
import random
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

from optional import catch_renew_journal as study
from tools import offerwatch_renew_journal as journal

keeper = journal.keeper
cal = journal.step.cal
BASE = journal.HEADER + b"A,10,11,90,70\nB,10,11,80,60\nA,20,21,90,90\nB,20,21,80,60\n"
NEXT = b"B,30,31,80,60\nA,30,31,90,70\n"
MORE = b"A,40,41,90,70\nB,40,41,80,80\n"
HOLD = journal.protocol.ERRORS


class Publication(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.home = Path(root.name).resolve()
        self.csv = self.home / "공개.csv"
        self.state = self.home / "원장 #?.sqlite"
        self.args = self.csv, self.state, "Shop"
        self.publish(BASE)

    def publish(self, raw):
        other = self.csv.with_suffix(".next")
        other.write_bytes(raw)
        other.replace(self.csv)

    def start(self):
        return journal.Session(*self.args)

    def saved(self):
        with closing(sqlite3.connect(self.state)) as db:
            return db.execute("SELECT * FROM publication").fetchone()

    def test_missing_inaccessible_or_incompatible_state_is_never_reset(self):
        with self.assertRaises(HOLD):
            self.start()
        self.assertFalse(self.state.exists())
        self.home.chmod(0o755)
        with self.assertRaises(HOLD):
            journal.initialize(*self.args)
        self.home.chmod(0o700)
        keeper.initialize(*self.args)
        original = self.state.read_bytes()
        with self.assertRaises(HOLD):
            journal.initialize(*self.args)
        with self.assertRaises(HOLD):
            self.start()
        self.assertEqual(original, self.state.read_bytes())
        self.assertEqual(keeper.Session(*self.args).text.encode(), cal.pack(BASE))

    def test_binding_permissions_and_links(self):
        journal.initialize(*self.args)
        self.assertEqual(self.state.stat().st_mode & 0o777, 0o600)
        with self.assertRaises(HOLD):
            keeper.Session(*self.args)
        with self.assertRaises(HOLD):
            journal.Session(self.csv, self.state, "Shop2")
        alias = self.home / "other.csv"
        alias.write_bytes(BASE)
        with self.assertRaises(HOLD):
            journal.Session(alias, self.state, "Shop")
        s = self.start()
        self.state.chmod(0o644)
        with self.assertRaises(HOLD):
            s.read()
        self.state.chmod(0o600)
        replacement = self.state.with_suffix(".replacement")
        replacement.write_bytes(self.state.read_bytes())
        replacement.chmod(0o600)
        replacement.replace(self.state)
        with self.assertRaises(HOLD):
            s.read()
        os.link(self.state, self.state.with_suffix(".copy"))
        with self.assertRaises(HOLD):
            self.start()

    def test_canonical_input_and_cumulative_limits(self):
        for invalid in [
            b"\xef\xbb\xbf" + BASE,
            BASE.replace(b"\n", b"\r\n"),
            BASE[:-1],
        ]:
            self.publish(invalid)
            with self.assertRaises(HOLD):
                journal.initialize(*self.args)
            self.assertFalse(self.state.exists())
        raw = (
            journal.HEADER
            + "".join(f"A,{i},{i},8,5\n" for i in range(1, 5001)).encode()
        )
        self.publish(raw)
        journal.initialize(*self.args)
        session = self.start()
        saved = self.saved()
        for invalid in (raw + b"A,5001,5001,8,5\n", raw + b"x" * cal.LIMIT + b"\n"):
            self.publish(invalid)
            with self.assertRaises(HOLD):
                session.read()
            self.assertEqual(self.saved(), saved)

    def test_unchanged_snapshot_and_multiple_new_panels_skip_full_parser(self):
        journal.initialize(*self.args)
        with (
            patch.object(cal, "pack", side_effect=AssertionError("full parse")),
            patch.object(
                journal.step, "advance", wraps=journal.step.advance
            ) as advance,
        ):
            first = self.start()
            self.assertEqual(first.read(), first.text)
            self.assertEqual(advance.call_count, 0)
            self.publish(BASE + NEXT + MORE)
            latest = self.start()
            self.assertEqual(first.read(), latest.text)
            self.assertEqual(advance.call_count, 2)
        self.assertEqual(latest.text.encode(), cal.pack(BASE + NEXT + MORE))

    def test_cache_damage_fails_closed_on_read_and_append(self):
        journal.initialize(*self.args)
        s = self.start()
        s.listeners[7] = s.at
        pristine = self.saved()
        # Corrupt a previously valid packet into another fully parseable one.
        replacement = cal.pack(BASE.replace(b"80,60", b"80,59"))
        self.assertNotEqual(pristine[-2], replacement)
        for column, value in (
            ("packet", replacement),
            ("packet", b""),
            ("digest", b"q" * 32),
            ("checksum", b"q" * 32),
            ("products", 3),
            ("end_ms", 22),
            ("bytes", len(BASE) - 1),
        ):
            with closing(sqlite3.connect(self.state)) as db, db:
                db.execute(f"UPDATE publication SET {column}=?", (value,))
            for raw in (BASE, BASE + NEXT):
                self.publish(raw)
                self.assertEqual(s.updates(), [])
                with self.assertRaises(HOLD):
                    self.start()
                with self.assertRaises(HOLD):
                    s.read()
            with closing(sqlite3.connect(self.state)) as db, db:
                db.execute(
                    "INSERT OR REPLACE INTO publication VALUES (?,?,?,?,?,?,?,?,?)",
                    pristine,
                )
        self.assertEqual(len(s.updates()), 1)
        self.assertEqual(s.updates(), [])

    def test_invalid_or_incomplete_batch_is_atomic(self):
        journal.initialize(*self.args)
        saved = self.saved()
        s = self.start()
        for tail in (
            NEXT[:-1],
            NEXT.splitlines(keepends=True)[0],
            NEXT.replace(b"B,", b"C,"),
            NEXT.replace(b"B,", b"A,"),
            NEXT.replace(b"90,70", b"90,99"),
            NEXT.replace(b",30,", b",21,"),
            NEXT.replace(b"\n", b"\r\n"),
            NEXT + MORE.replace(b",41,", b",42,", 1),
            NEXT + NEXT,
            NEXT + b"\xef\xbb\xbf" + MORE,
            NEXT + MORE.replace(b",70", b",070"),
        ):
            self.publish(BASE + tail)
            with self.assertRaises(HOLD):
                s.read()
            self.assertEqual(self.saved(), saved)
            self.assertEqual(s.scope, BASE)
        self.publish(BASE + NEXT + MORE)
        self.assertEqual(s.read().encode(), cal.pack(BASE + NEXT + MORE))

    def test_file_replacement_during_publication_rolls_back(self):
        journal.initialize(*self.args)
        saved = self.saved()
        self.publish(BASE + NEXT)
        old = journal.step.advance

        def raced(*args, **kwargs):
            result = old(*args, **kwargs)
            self.publish(BASE + NEXT + MORE)
            return result

        with (
            patch.object(journal.step, "advance", side_effect=raced),
            self.assertRaises(HOLD),
        ):
            self.start()
        self.assertEqual(saved, self.saved())
        self.assertEqual(self.start().text.encode(), cal.pack(BASE + NEXT + MORE))

    def test_concurrent_sessions_advance_a_single_frontier(self):
        journal.initialize(*self.args)
        gate = Barrier(4, timeout=5)
        self.publish(BASE + NEXT)

        def open_once(_):
            gate.wait()
            return self.start().text.encode()

        with (
            patch.object(
                journal.step, "advance", wraps=journal.step.advance
            ) as advance,
            ThreadPoolExecutor(max_workers=4) as pool,
        ):
            self.assertEqual(
                list(pool.map(open_once, range(4))), [cal.pack(BASE + NEXT)] * 4
            )
            self.assertEqual(advance.call_count, 1)
        self.publish(BASE)
        with self.assertRaises(HOLD):
            self.start()

    def test_exact_equivalence_with_variable_prices_reordered_and_skipped_polls(self):
        rng = random.Random(20261229)
        ids = [f"S{n}" for n in range(17)]
        reference = (self.csv, self.home / "full.sqlite", "Shop")
        raw = journal.HEADER
        for i in range(1, 52):
            rng.shuffle(ids)
            for item in ids:
                regular = rng.randrange(2, 150)
                price = regular if rng.randrange(3) == 0 else rng.randrange(1, regular)
                raw += f"{item},{3 * i},{3 * i + 1},{regular},{price}\n".encode()
            if i == 1 or i % 5 == 0:
                continue
            self.publish(raw)
            if i == 2:
                journal.initialize(*self.args)
                keeper.initialize(*reference)
            self.assertEqual(self.start().text, keeper.Session(*reference).text)

    def test_real_subprocess_rejects_even_an_invisible_rewrite_after_restart(self):
        messages = [
            {
                "jsonrpc": "2.0",
                "method": "initialize",
                "id": 1,
                "params": {
                    "protocolVersion": journal.protocol.LEGACY,
                    "clientInfo": {"name": "local", "version": "1"},
                    "capabilities": {},
                },
            },
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {
                "jsonrpc": "2.0",
                "method": "resources/read",
                "id": 2,
                "params": {"uri": journal.public.URI},
            },
        ]
        wire = "".join(json.dumps(m) + "\n" for m in messages).encode()

        def call(command, fail=False):
            p = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    "-S",
                    "-m",
                    "tools.offerwatch_renew_journal",
                    command,
                    "Shop",
                    str(self.csv),
                    str(self.state),
                ],
                cwd=study.cal.ROOT,
                input=wire,
                capture_output=True,
                check=False,
                timeout=10,
            )
            self.assertEqual(p.returncode, 2 if fail else 0, p.stderr)
            self.assertEqual(p.stderr, b"hold\n" if fail else b"")
            if command == "init" or fail:
                self.assertEqual(p.stdout, b"")
                return
            body = json.loads(p.stdout.splitlines()[1])["result"]["contents"][0]
            self.assertEqual(body["uri"], journal.public.URI)
            self.assertEqual(body["text"].encode(), cal.pack(self.csv.read_bytes()))

        call("init")
        self.publish(BASE + NEXT)
        call("mcp")
        same = (BASE + NEXT).replace(b"90,70", b"90,69", 1)
        self.assertEqual(cal.pack(BASE + NEXT), cal.pack(same))
        for bad in (BASE, same, BASE.replace(b"90,90", b"90,70") + NEXT + MORE):
            self.publish(bad)
            call("mcp", fail=True)
        self.publish(BASE + NEXT + MORE)
        call("mcp")


class RecordedTrial(unittest.TestCase):
    def test_fixed_outputs_and_accounting(self):
        doc = json.loads(study.FILE.read_bytes())
        summary = study.verify(doc)
        self.assertEqual(summary["outputs_per_pass"], 784)
        self.assertEqual(summary["passes"], 4)
        for field in ("elapsed_ns", "seller_ns", "csv_ns"):
            changed = copy.deepcopy(doc)
            changed["runs"][0]["groups"][study.prior.KEYS[0]]["journal"][field] += 1
            with self.assertRaises(ValueError):
                study.verify(changed)
        for group in ("sources", "digests"):
            changed = copy.deepcopy(doc)
            changed[group] = None
            with self.assertRaises(ValueError):
                study.verify(changed)
