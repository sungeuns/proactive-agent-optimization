"""Seller and assistant rehearsal, with no outside addresses or notifications."""

import io
import json
import os
import shutil
import subprocess
import sys
import zipfile
from itertools import permutations
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch

from optional import catch_kit as kit
from tools import offerwatch_catch_signal as exercise

source = exercise.seller
sample = exercise.sync.base.sample
AT = 1767225600


class Batch(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.samples = kit.signal_examples()
        self.reference = self.samples["Store.jsonl"]
        self.files = [
            self.write(file[-6:], raw)
            for file, raw in self.samples.items()
            if file.endswith(".csv")
        ]

    def write(self, name, raw):
        path = self.root / name
        path.write_bytes(raw)
        return path

    def run_app(self, *args, data=b""):
        app = self.write("OfferWatch-Signal.pyz", kit.signal_app())
        return subprocess.run(
            [sys.executable, "-I", "-B", "-S", app, *args],
            capture_output=True,
            input=data,
            timeout=15,
            cwd=self.root,
            check=False,
        )

    def test_order_and_privacy(self):
        history = self.root / "public"
        for path in self.files:
            source.publish("Store", history, path.read_bytes())
        self.assertEqual(history.read_bytes(), self.reference)
        for selected in permutations(self.files):
            self.assertEqual(exercise.assemble("Store", selected), self.reference)
        for token in (b"WC-1", b"WC-2", b"95000", b"100000", b"budget", b"mpn"):
            self.assertNotIn(token, self.reference)
        result = self.run_app("export", "Store", *reversed(self.files))
        self.assertEqual(
            (result.returncode, result.stdout, result.stderr), (0, self.reference, b"")
        )

    def test_no_clobber_or_partial_file(self):
        target = self.root / "own.jsonl"
        first, second, third = self.files
        wrong = self.run_app("save", "Store", target, third, first, second, first)
        self.assertEqual((wrong.returncode, wrong.stdout), (2, b""))
        self.assertEqual(wrong.stderr, b"duplicate_time 1767225600 2 4\nhold\n")
        self.assertFalse(target.exists())
        done = self.run_app("save", "Store", target, third, first, second)
        self.assertEqual((done.returncode, done.stderr), (0, b""))
        info = json.loads(done.stdout)
        self.assertEqual(info["status"], "saved")
        self.assertEqual(info["sha256"], source.stamp(self.reference))
        self.assertEqual(info["lines"], 3)
        self.assertEqual(target.stat().st_mode & 0o777, 0o600)
        self.assertEqual(target.read_bytes(), self.reference)
        link = self.root / "shortcut.jsonl"
        link.symlink_to(target)
        empty = self.write("empty.jsonl", b"")
        for name in (target, link, first, empty, self.root / ".secret.jsonl"):
            with self.subTest(name=name.name), self.assertRaises(ValueError):
                exercise.save("Store", name, [first, second])
        self.assertEqual(empty.read_bytes(), b"")
        self.assertEqual(target.read_bytes(), self.reference)
        self.assertTrue(link.is_symlink())

    def test_atomic_no_replace_when_competing_writer_wins(self):
        target = self.root / "own.jsonl"
        real_link = os.link

        def publish_first(src, dest):
            target.write_bytes(b"won")
            real_link(src, dest)

        with (
            patch.object(os, "link", publish_first),
            self.assertRaises(FileExistsError),
        ):
            exercise.save("Store", target, self.files)
        self.assertEqual(target.read_bytes(), b"won")

    def test_stock_change_and_no_change(self):
        public = self.root / "journal"
        first, second, third = self.files
        for path in (first, second):
            path.write_bytes(path.read_bytes().replace(b"in_stock", b"out_of_stock", 1))
        for file in self.files:
            source.publish("Books", public, file.read_bytes())
        result = exercise.assemble("Books", [second, third, first])
        self.assertEqual(result, public.read_bytes())
        self.assertEqual(result.count(b"BOOK"), 1)
        self.assertEqual(json.loads(result.splitlines()[1])[-1], [])

    def test_hold_on_duplicates_and_untrusted_paths(self):
        first, second, third = self.files
        copied = self.write("alias", first.read_bytes())
        link = self.root / "link"
        link.symlink_to(second)
        fifo = self.root / "pipe"
        os.mkfifo(fifo)
        for paths in (
            [],
            [first],
            self.files * 57,
            [first, first],
            [first, copied],
            [first, link],
            [first, self.root],
            [first, fifo],
        ):
            with self.subTest(paths=len(paths)), self.assertRaises(ValueError):
                exercise.assemble("Store", paths)
        other = self.write("other", sample(AT, 8000))
        for args in (
            ["export", "Store", first, third, second, other],
            ["export", "Store", first, second, "missing"],
            ["export", "../", first, second],
            ["trial"],
            ["replay", "Other"],
            ["demo", "https://shop.example"],
        ):
            result = self.run_app(*args, data=self.reference)
            self.assertEqual(
                (result.returncode, result.stdout, result.stderr), (2, b"", b"hold\n")
            )

    def test_bad_roster_and_invalid_inputs(self):
        second = self.files[1].read_bytes()
        cases = (
            second.replace(b"WC-2", b"WC-3"),
            second.replace(b"WC-1", b""),
            second.replace(b"PEN,", b"PEN2,"),
            second.split(b"PEN,")[0],
            second.replace(b"KRW", b"USD", 1),
            second.replace(b",mpn,", b",id,"),
            second.replace(b"in_stock", b"unknown"),
            second.replace(b"00:01:00Z", b"00:02:00Z", 1),
            sample(AT + 181, 1000),
            b"\xfe\xff",
            b"",
            b"a" * (source.feed.LIMIT + 1),
        )
        with patch.object(exercise, "now", return_value=(AT + 180) * 1000):
            for data in cases:
                with self.subTest(data=data[:60]), self.assertRaises(ValueError):
                    exercise.assemble(
                        "Store", [self.files[0], self.write("test", data)]
                    )

    def test_reject_empty_single_future_and_broken_revisions_before_start(self):
        a, b, c = self.reference.splitlines(keepends=True)
        with (
            patch.object(exercise.lab, "host") as serve,
            patch.object(exercise, "now", return_value=(AT + 100) * 1000),
        ):
            for data in (b"", a, a + a, a + c, b + c, b + a, a + b[:-1], a + b + c):
                with self.subTest(raw=data[:80]), self.assertRaises(ValueError):
                    exercise.replay(self.root, "Store", data)
            serve.assert_not_called()

    def test_starter(self):
        raw = kit.signal_starter()
        self.assertEqual(raw, kit.signal_starter())
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(len(z.namelist()), len(set(z.namelist())))
            self.assertIn("START.ko.md", z.namelist())
            self.assertEqual(z.read("OfferWatch-Sync.pyz"), kit.sync_app())
            for key, data in kit.signal_files().items():
                self.assertEqual(z.read(key), data)

    def test_inert_check_without_socket(self):
        expected = exercise.wake.source.metadata(self.reference, "Store")
        with patch.object(exercise.lab, "host") as server:
            self.assertEqual(
                exercise.inspect_history("Store", self.reference), expected
            )
            server.assert_not_called()
        result = self.run_app("inspect", "Store", data=self.reference)
        self.assertEqual((result.returncode, result.stderr), (0, b""))
        self.assertEqual(json.loads(result.stdout), {"status": "checked", **expected})
        for args in (["inspect", "Other"], ["restore", "Store", "01.csv"]):
            check = self.run_app(*args, data=self.reference)
            self.assertEqual((check.returncode, check.stdout), (2, b""))
        self.assertEqual(self.files[0].read_bytes(), self.samples["samples/01.csv"])

    @skipUnless(
        os.environ.get("CATCH_STORE_SCALE") == "1" and shutil.which("openssl"),
        "opt-in loopback",
    )
    def test_observe_independent_restored_copy(self):
        out = self.root / "received.jsonl"
        result = self.run_app("restore", "Store", out, data=self.reference)
        self.assertEqual((result.returncode, result.stderr), (0, b""))
        self.assertEqual(json.loads(result.stdout)["status"], "recovered")
        self.assertEqual(out.read_bytes(), self.reference)
        self.assertEqual(out.stat().st_mode & 0o777, 0o600)
        other = self.run_app("restore", "Store", out, data=self.reference)
        self.assertEqual(other.returncode, 2)
        self.assertEqual(out.read_bytes(), self.reference)

    @skipUnless(
        os.environ.get("CATCH_STORE_SCALE") == "1" and shutil.which("openssl"),
        "opt-in loopback",
    )
    def test_small_and_full_replay(self):
        inputs = [
            self.write(f"s{i}", sample(AT + i, 4000 + 1000 * (i % 2)))
            for i in range(168)
        ]
        for size in (2, 168):
            with self.subTest(size=size):
                journal = exercise.assemble("Store", inputs[:size])
                result = self.run_app("trial", "Store", *reversed(inputs[:size]))
                self.assertEqual((result.returncode, result.stderr), (0, b""))
                reply = json.loads(result.stdout)
                self.assertGreater(reply.pop("tls_bytes"), 0)
                self.assertEqual(
                    reply,
                    {
                        "status": "recovered",
                        "displayed": False,
                        "checkouts": 0,
                        "lines": size,
                        "added": size - 1,
                        "end": AT + size - 1,
                        "sha256": source.stamp(journal),
                        "public_bytes": len(journal),
                    },
                )
