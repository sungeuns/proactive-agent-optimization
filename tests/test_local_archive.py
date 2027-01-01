"""Local archive safety checks. All test inputs live in a private temporary tree."""

import io
import os
import shutil
import stat
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_local_archive as archive


@unittest.skipUnless(
    os.name == "posix" and shutil.which("zstd"), "Linux and zstd required"
)
class LocalArchive(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name) / "artifacts"
        replacement = patch.multiple(
            archive, BASE=self.base, MIN_BYTES=10000, CHUNK=1024
        )
        replacement.start()
        self.addCleanup(replacement.stop)
        self.key = "steam/test.csv"
        self.path = self.base / self.key
        self.path.parent.mkdir(parents=True)
        self.data = b"10,100000\n" * 1200
        self.path.write_bytes(self.data)
        self.path.chmod(0o640)
        self.time = 1700000000123456789
        os.utime(self.path, ns=(self.time, self.time))
        self.saved = self.base / archive.VAULT / (self.key + ".pack")

    @staticmethod
    def cli(*options):
        output = io.StringIO()
        with redirect_stdout(output):
            archive.main(list(options))
        return output.getvalue()

    def test_read_only_by_default(self):
        self.assertIn('"packed": 0', self.cli())
        self.assertEqual(self.path.read_bytes(), self.data)
        self.assertFalse((self.base / archive.VAULT).exists())

    def test_round_trip_and_resume(self):
        self.assertIn('"packed": 1', self.cli("--pack"))
        self.assertFalse(self.path.exists())
        self.assertIn('"verified": 1', self.cli())
        self.assertIn('"restored": 1', self.cli("--restore", "--file", self.key))
        self.assertEqual(self.path.read_bytes(), self.data)
        self.assertEqual(self.path.stat().st_mtime_ns, self.time)
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o640)
        inode = self.path.stat().st_ino
        self.assertIn('"restored": 0', self.cli("--restore"))
        self.assertEqual(self.path.stat().st_ino, inode)
        self.assertIn('"packed": 1', self.cli("--pack"))
        self.assertFalse(self.path.exists())
        self.assertTrue(self.saved.is_dir())

    def test_scope(self):
        other = [
            self.path.parent / "small.csv",
            self.path.parent / "note.json",
            self.base / "private" / "more.csv",
            self.path.parent / "child" / "nested.csv",
        ]
        for i, p in enumerate(other):
            p.parent.mkdir(exist_ok=True)
            p.write_bytes(self.data if i else b"abc")
        self.cli("--pack")
        self.assertTrue(all(p.exists() for p in other))
        for name in (
            "../steam/test.csv",
            "/steam/test.csv",
            "steam/../test.csv",
            "steam/sub/x.csv",
            "private/large.csv",
            "steam/ü.csv",
            "steam/file.json",
        ):
            with self.subTest(path=name), self.assertRaises(ValueError):
                self.cli("--pack", "--file", name)

    def test_reject_linked_source(self):
        other = self.path.parent / "alias.csv"
        for make in (os.symlink, os.link):
            make(self.path, other)
            with self.assertRaises(ValueError):
                self.cli("--pack", "--file", "steam/alias.csv")
            self.assertEqual(self.path.read_bytes(), self.data)
            other.unlink()

    def test_reject_archive_symlink(self):
        (self.base / archive.VAULT).symlink_to(self.path.parent)
        with self.assertRaises(ValueError):
            self.cli("--pack")
        self.assertTrue(self.path.exists())

    def test_reject_existing_input(self):
        self.cli("--pack")
        self.path.write_bytes(b"B" * len(self.data))
        self.path.chmod(0o640)
        os.utime(self.path, ns=(self.time, self.time))
        for action in ("--restore", "--pack"):
            with self.assertRaises(ValueError):
                self.cli(action)
            self.assertEqual(self.path.read_bytes(), b"B" * len(self.data))
        self.assertTrue(self.saved.exists())

    def test_interrupt_after_publish(self):
        with (
            patch.object(archive, "verify", side_effect=InterruptedError),
            self.assertRaises(InterruptedError),
        ):
            self.cli("--pack")
        self.assertEqual(self.path.read_bytes(), self.data)
        self.assertTrue(self.saved.is_dir())
        self.assertIn('"packed": 1', self.cli("--pack"))
        self.assertIn('"verified": 1', self.cli())

    def test_corrupt_archive_stops_restore(self):
        self.cli("--pack")
        for member in ("data.zst", "metadata"):
            file = self.saved / member
            raw = file.read_bytes()
            file.write_bytes(raw[:-12])
            with self.assertRaises(ValueError):
                self.cli("--restore")
            self.assertFalse(self.path.exists())
            file.write_bytes(raw)

    def test_corrupt_archive_cannot_remove_source(self):
        self.cli("--pack")
        self.cli("--restore")
        (self.saved / "data.zst").write_bytes(b"invalid")
        with self.assertRaises(ValueError):
            self.cli("--pack")
        self.assertEqual(self.path.read_bytes(), self.data)

    def test_metadata_only_change_preserves_both_copies(self):
        self.cli("--pack")
        self.cli("--restore")
        self.path.chmod(0o600)
        with self.assertRaises(ValueError):
            self.cli("--pack")
        self.path.chmod(0o640)
        os.utime(self.path, ns=(self.time, self.time + 1))
        with self.assertRaises(ValueError):
            self.cli("--pack")
        self.assertEqual(self.path.read_bytes(), self.data)
        self.assertTrue((self.saved / "data.zst").exists())

    def test_modified_source_while_checking_cannot_be_deleted(self):
        inspect = archive.verify

        def change(*args):
            result = inspect(*args)
            self.path.write_bytes(b"new records")
            return result

        with patch.object(archive, "verify", change), self.assertRaises(ValueError):
            self.cli("--pack")
        self.assertEqual(self.path.read_bytes(), b"new records")
        self.assertTrue((self.saved / "data.zst").exists())

    def test_archive_bound_to_original_location(self):
        self.cli("--pack")
        moved = self.saved.with_name("elsewhere.csv.pack")
        self.saved.rename(moved)
        with self.assertRaises(ValueError):
            self.cli("--restore")
        self.assertFalse((self.path.parent / "elsewhere.csv").exists())
        self.assertTrue((moved / "data.zst").exists())

    def test_restore_loses_race_with_new_input(self):
        self.cli("--pack")
        publish = os.link

        def race(tmp, target):
            target.write_bytes(b"changed")
            publish(tmp, target)

        with patch.object(archive.os, "link", race), self.assertRaises(FileExistsError):
            self.cli("--restore")
        self.assertEqual(self.path.read_bytes(), b"changed")
        self.assertTrue((self.saved / "data.zst").exists())

    def test_missing_compressor_keeps_source(self):
        with (
            patch.object(archive.subprocess, "run", side_effect=OSError),
            self.assertRaises(OSError),
        ):
            self.cli("--pack")
        self.assertEqual(self.path.read_bytes(), self.data)
        self.assertFalse(self.saved.exists())
