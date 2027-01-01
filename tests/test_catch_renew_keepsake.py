"""SQLite backups, independently known latest prices and exact portable summaries."""

import json
import random
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import zipfile
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from optional import catch_renew_keepsake as replay
from optional import catch_renew_keepsake_data as study
from optional import catch_renew_keepsake_kit as kit
from tools import offerwatch_renew_keepsake as store
from tools import offerwatch_renew_keepsake_copy as snap
from tools import offerwatch_renew_keepsake_portable as small

u = store.u


class Seller(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.db, self.marker, self.csv, self.latest, self.file, self.copy = [
            self.root / n
            for n in ("본체.db", "표식", "현재.csv", "최신", "summary.owk", "사본.db")
        ]
        self.args = (self.marker, self.csv, self.latest)
        self.sources = store.feed.timeline(kit.engine()["example.csv"])
        prev = None
        self.heads = []
        for raw in self.sources:
            prev = store.advance(self.db, raw, prev)
            self.heads.append(prev)
        self.marker.write_bytes(prev)
        self.csv.write_bytes(raw)
        self.latest.write_bytes(u.head(raw, 10, 20))
        self.expected = snap.checked(self.db, *self.args, now=10)
        self.original = small.export(self.db, *self.args, now=11)
        self.file.write_bytes(self.original)

    def test_intact(self):
        self.assertEqual(len(self.original), 19)
        self.assertEqual(small.read(self.file, *self.args, now=19), self.expected)
        self.assertEqual(
            snap.backup(self.db, *self.args, self.copy, now=17),
            store.feed.marker(self.expected),
        )
        self.db.rename(self.root / "offline")
        self.assertEqual(snap.checked(self.copy, *self.args, now=18), self.expected)
        self.assertEqual(small.read(self.file, *self.args, now=19), self.expected)
        p = store.feed.decode(self.expected)
        for joined, cap, wanted in [
            (1, 100000, 7),
            (1, 100001, 5),
            (2, 103000, 2),
            (3, 103000, None),
            (1, 98999, None),
        ]:
            self.assertEqual(
                store.feed.witness(p, "OW-A", joined, cap, "continuous"), wanted
            )

    def test_closed_copy_from_uncheckpointed_writer(self):
        with closing(sqlite3.connect(self.db)) as c:
            self.assertEqual(c.execute("PRAGMA journal_mode=WAL").fetchone()[0], "wal")
            c.execute("PRAGMA wal_autocheckpoint=0")
            c.execute("BEGIN")
            c.execute("SELECT head FROM snapshot").fetchone()
            old = self.sources[-1]
            new = old.replace(b"r8,", b"r9,")
            self.marker.write_bytes(store.advance(self.db, new, self.heads[-1]))
            self.csv.write_bytes(new)
            self.latest.write_bytes(u.head(new, 20, 30))
            self.assertGreater((self.root / "본체.db-wal").stat().st_size, 0)
            snap.backup(self.db, *self.args, self.copy, now=20)
            self.assertEqual(
                store.feed.decode(snap.checked(self.copy, *self.args, now=21))[
                    "revision"
                ],
                9,
            )

    def test_no_clobber(self):
        self.copy.write_text("keep")
        with self.assertRaises(ValueError):
            snap.backup(self.db, *self.args, self.copy, now=15)
        self.assertEqual(self.copy.read_text(), "keep")

    def test_live_marker_rejects_relabelled_old_backup(self):
        past = self.root / "past"
        prev = None
        for raw in self.sources[:-1]:
            prev = store.advance(past, raw, prev)
        self.marker.write_bytes(prev)
        self.csv.write_bytes(self.sources[-2])
        with self.assertRaises(ValueError):
            snap.checked(past, *self.args, now=10)

    def test_expiry_during_read(self):
        for value in (9, 20):
            with self.assertRaises(ValueError):
                small.read(self.file, *self.args, now=value)
        for clocks in ([19, 20], [14, 13]):
            with (
                patch.object(snap, "clock", side_effect=clocks),
                self.assertRaises(ValueError),
            ):
                snap.checked(self.db, *self.args)

    def test_inconsistent_current_and_header(self):
        for v in self.heads[:-1]:
            self.marker.write_bytes(v)
            with self.assertRaises(ValueError):
                small.read(self.file, *self.args, now=11)
        self.marker.write_bytes(self.heads[-1])
        self.csv.write_bytes(self.sources[-1].replace(b"04524", b"04525"))
        self.latest.write_bytes(u.head(self.csv.read_bytes(), 10, 20))
        with self.assertRaises(ValueError):
            small.read(self.file, *self.args, now=11)

    def test_retry_is_exact(self):
        self.assertEqual(
            store.advance(self.db, self.sources[-1], self.heads[-2]), self.heads[-1]
        )
        for raw, head in [
            (self.sources[0], None),
            (self.sources[-1], self.heads[-3]),
            (self.sources[-1].replace(b"95000", b"95001"), self.heads[-2]),
            (self.sources[-1].replace(b"r8", b"r10"), self.heads[-1]),
        ]:
            with self.assertRaises(ValueError):
                store.advance(self.db, raw, head)
        self.assertEqual(snap.checked(self.db, *self.args, now=16), self.expected)

    def test_damage_in_every_bit(self):
        for i in range(len(self.original) * 8):
            doc = bytearray(self.original)
            doc[i // 8] ^= 1 << (i % 8)
            self.file.write_bytes(doc)
            with self.assertRaises(ValueError):
                small.read(self.file, *self.args, now=17)

    def test_canonical_encoding_and_bounds(self):
        for bad in [
            b"",
            self.original + b"x",
            self.original[:-1],
            small.HEADER + b"\x80\x00" + self.original[5:],
            small.HEADER + b"\xff" * 12,
            small.HEADER + b"\0\0",
            small.HEADER + b"\0\1\0\2",
            small.HEADER + b"\0\1\x08\1",
        ]:
            with self.assertRaises(ValueError):
                small.decode(bad, ["OW-A"], 8)

    def test_random_export_matches_independent_replay(self):
        rng = random.Random(31400)
        for n in (2, 7, 64, 127, 128, 383, 1024):
            for j in range(36):
                values = [
                    rng.choice((0, 1, 127, 128, 65535, u.MAX, rng.randint(1, u.MAX)))
                    for _ in range(n)
                ]
                if j == 0:
                    values = list(range(n, 0, -1))
                wall, points = study.summarize(values)
                expected = study.variable(values, wall, points)[-1]
                raw = store.pack({"sku": (wall, points)})
                doc = small.encode(raw, ["sku"], n)
                self.assertEqual(doc, small.HEADER + expected)
                self.assertEqual(small.decode(doc, ["sku"], n), raw)

    def test_all_store_payloads_match_reference(self):
        for mode in replay.PINS:
            shop = replay.load(mode)
            history, _, _ = replay.s.bench(
                shop["bench"], mode == "repeat", iter(shop["metrics"][1:])
            )
            for i in range(1, 7):
                raw = replay.build(history[:i])[0]
                doc = small.encode(raw, replay.plan.SKUS, i)
                self.assertEqual(small.decode(doc, replay.plan.SKUS, i), raw)
                combined = bytearray(small.HEADER)
                for k in sorted(replay.plan.SKUS):
                    v = [h[k] or 0 for h in history[:i]]
                    combined.extend(study.variable(v, *study.summarize(v))[-1])
                self.assertEqual(doc, bytes(combined))
            self.assertEqual(len(doc), 531)

    def test_demo_in_empty_directory(self):
        import io

        with zipfile.ZipFile(io.BytesIO(kit.bundle())) as z:
            z.extractall(self.root / "체험판")
        value = json.loads(
            subprocess.check_output(
                [sys.executable, "-I", "-B", "-S", "demo.py"],
                cwd=self.root / "체험판",
                timeout=20,
            )
        )
        self.assertEqual(value["accepted"]["witness"], 7)
        self.assertEqual(value["sent"], 0)
        self.assertFalse(value["duplicate"])
        self.assertTrue(value["staleRejected"])
