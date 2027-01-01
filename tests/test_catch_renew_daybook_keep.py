import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_daybook as book
from tools import offerwatch_renew_daybook_keep as app


def day(n):
    return f"2026-12-{n:02}"


def csv(n, amount=100, available=1, sku="A"):
    return (
        book.HEADER + f"\n{day(n)},Demo,{sku},01234,{amount},{available}\n"
    ).encode()


def combine(a, b):
    return a + b.split(b"\n", 1)[1]


class KeepTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.archive = self.root / "private" / "week.csv"
        self.source = self.root / "daily.csv"

    def add(self, n, data=None):
        self.source.write_bytes(csv(n) if data is None else data)
        return app.keep(self.archive, self.source, day(n))

    def test_roll_calendar_and_keep_gaps_and_sold_out(self):
        for n in range(1, 8):
            self.add(n)
        self.add(8, csv(8, 93, 0))
        self.assertEqual(self.archive.read_bytes().count(b"Demo"), 8)
        info = self.add(10, csv(10, 85))
        raw = self.archive.read_bytes()
        self.assertEqual(
            info,
            {
                "status": "updated",
                "asOf": day(10),
                "days": 7,
                "rows": 7,
                "sent": 0,
                "orders": 0,
            },
        )
        self.assertIn(b"01234,93,0", raw)
        self.assertNotIn(day(2).encode(), raw)
        self.assertIn(day(3).encode(), raw)
        self.assertNotIn(day(9).encode(), raw)
        self.assertEqual(book.exercise(raw, 95, 5), [["A", "hold", "candidate"]])
        self.assertEqual(self.add(20)["days"], 1)

    def test_private_permissions(self):
        self.add(1)
        for path, mode in [(self.archive.parent, 0o700), (self.archive, 0o600)]:
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), mode)
            self.assertEqual(path.stat().st_uid, os.getuid())

    def test_replay_semantic_noop(self):
        a, b = csv(1), csv(1, sku="B")
        self.add(1, combine(b, a))
        before = self.archive.stat()
        reordered = b"\xef\xbb\xbf" + combine(a, b).replace(b"\n", b"\r\n")
        self.assertEqual(self.add(1, reordered)["status"], "unchanged")
        self.assertEqual(before, self.archive.stat())

    def test_conflicts_past_and_scope(self):
        initial = csv(2, 88, 0)
        self.add(2, initial)
        for n, raw in [
            (1, csv(1)),
            (2, csv(2, 90, 0)),
            (2, csv(2, 88)),
            (2, combine(initial, csv(2, sku="B"))),
            (15, csv(15).replace(b"Demo", b"Other")),
            (15, csv(15).replace(b"01234", b"67890")),
        ]:
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                self.add(n, raw)
            self.assertEqual(self.archive.read_bytes(), initial)

    def test_invalid_daily(self):
        for raw in [
            b"",
            csv(2),
            combine(csv(1), csv(2)),
            combine(csv(1), csv(1)),
            csv(1, 0),
            csv(1, 100, 2),
            b"x" * (book.LIMIT + 1),
        ]:
            with self.assertRaises(ValueError):
                self.add(1, raw)
        with self.assertRaises(ValueError):
            app.merge(None, csv(1), "20261201")
        self.assertFalse(self.archive.exists())

    def test_merged_limits(self):
        self.add(1)
        for key, cap in [("MAX_ROWS", 1), ("LIMIT", len(csv(1)) + 1)]:
            with patch.object(book, key, cap), self.assertRaises(ValueError):
                self.add(2)
            self.assertEqual(self.archive.read_bytes(), csv(1))

    def test_insecure_permissions(self):
        self.add(1)
        for path, mode in [(self.archive.parent, 0o755), (self.archive, 0o644)]:
            old = stat.S_IMODE(path.stat().st_mode)
            path.chmod(mode)
            with self.assertRaises(ValueError):
                self.add(2)
            path.chmod(old)
        self.assertEqual(self.archive.read_bytes(), csv(1))

    def test_links(self):
        self.add(1)
        link = self.root / "linked"
        link.symlink_to(self.archive.parent)
        self.source.write_bytes(csv(2))
        for dest, src in [
            (link / "week.csv", self.source),
            (self.archive, link / "week.csv"),
            (self.archive, self.archive),
        ]:
            with self.assertRaises((ValueError, OSError)):
                app.keep(dest, src, day(2))
        for path in [self.archive, self.source]:
            alias = path.with_name("alias")
            for create in [alias.symlink_to, alias.hardlink_to]:
                create(path)
                with self.assertRaises((ValueError, OSError)):
                    if path == self.archive:
                        app.keep(alias, self.source, day(2))
                    else:
                        app.keep(self.archive, alias, day(2))
                alias.unlink()
        self.assertEqual(self.archive.read_bytes(), csv(1))

    def test_fifo(self):
        os.mkfifo(self.source)
        with self.assertRaises(ValueError):
            app.keep(self.archive, self.source, day(1))

    def test_replace_failure(self):
        self.add(1)
        with (
            patch.object(app.os, "replace", side_effect=OSError),
            self.assertRaises(OSError),
        ):
            self.add(2)
        self.assertEqual(self.archive.read_bytes(), csv(1))
        self.assertEqual(list(self.archive.parent.iterdir()), [self.archive])

    def test_stale_daily_during_write(self):
        self.add(1)
        replacement = self.root / "later"
        replacement.write_bytes(csv(2, 99))
        with (
            patch.object(
                app.os, "fsync", side_effect=lambda _: replacement.replace(self.source)
            ),
            self.assertRaises(ValueError),
        ):
            self.add(2)
        self.assertEqual(self.archive.read_bytes(), csv(1))
        self.assertEqual(list(self.archive.parent.iterdir()), [self.archive])

    def test_damaged_archive_requires_operator(self):
        self.add(1)
        for raw in [b"", b"broken", csv(1) + b"broken", combine(csv(1), csv(9))]:
            self.archive.write_bytes(raw)
            with self.assertRaises(ValueError):
                self.add(10)
            self.assertEqual(self.archive.read_bytes(), raw)

    def test_concurrent_conflict(self):
        self.add(1)

        def writer(price):
            source = self.root / str(price)
            source.write_bytes(csv(2, price))
            try:
                app.keep(self.archive, source, day(2))
                return price
            except ValueError:
                return None

        with ThreadPoolExecutor(2) as pool:
            winners = list(filter(None, pool.map(writer, [80, 90])))
        self.assertEqual(len(winners), 1)
        self.assertEqual(self.archive.read_bytes(), combine(csv(1), csv(2, winners[0])))

    def test_standalone_cli(self):
        shutil.copyfile(app.__file__, self.root / "keep.py")
        shutil.copyfile(book.__file__, self.root / "prices.py")
        self.source.write_bytes(csv(1))

        def run(n):
            return subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    "-S",
                    "keep.py",
                    "private/week.csv",
                    "daily.csv",
                    "--day",
                    day(n),
                ],
                cwd=self.root,
                timeout=8,
                capture_output=True,
                check=False,
            )

        result = run(1)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["status"], "updated")
        failed = run(2)
        self.assertEqual(failed.returncode, 2)
        self.assertEqual(json.loads(failed.stderr), {"status": "hold"})
        self.assertFalse(failed.stdout)
