"""Exercise the offline review archive through a real Linux terminal."""

import os
import pty
import select
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path

from optional import lantern_latch_pulse_assistant_kit as assistant
from optional import lantern_latch_pulse_confirm_trial as trial
from optional import lantern_latch_pulse_review_kit as kit
from tools import lantern_latch_pulse_confirm as confirm
from tools import lantern_latch_pulse_review as review


@contextmanager
def terminal():
    master, slave = pty.openpty()
    try:
        yield master, slave
    finally:
        os.close(slave)
        os.close(master)


class Review(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.blob = kit.build()

    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.folder = Path(tmp).resolve()
        self.env = {"HOME": tmp, "TMPDIR": tmp, "PATH": "/usr/bin:/bin"}
        self.archive = self.folder / kit.NAME
        self.archive.write_bytes(self.blob)

    def test_only_entry_and_guide_change(self):
        with (
            zipfile.ZipFile(BytesIO(assistant.build())) as original,
            zipfile.ZipFile(self.archive) as package,
        ):
            self.assertIsNone(package.testzip())
            self.assertCountEqual(package.namelist(), original.namelist())
            self.assertEqual(package.read("__main__.py"), kit.ENTRY.read_bytes())
            self.assertEqual(package.read("START.ko.md"), kit.GUIDE.read_bytes())
            for name in original.namelist():
                if name not in {"__main__.py", "START.ko.md"}:
                    self.assertEqual(package.read(name), original.read(name), name)

    def interact(self, lang, answer, *, private=False, approved=False):
        argv = [sys.executable, "-I", "-B"]
        if private:
            argv.extend(["-c", trial.MARKER])
        argv.append(str(self.archive))
        if lang != "ko":
            argv.extend(["--lang", lang])
        if private:
            argv.extend(
                ["--source", "shop.db", "--device", "agent.db", "--series", "Cafe"]
            )
        with (
            terminal() as (master, slave),
            tempfile.TemporaryFile(dir=self.folder) as audit,
            subprocess.Popen(
                argv,
                cwd=self.folder,
                env=self.env,
                stdin=slave,
                stdout=slave,
                stderr=audit,
            ) as proc,
        ):
            try:
                deadline = time.monotonic() + 5
                prompt = b""
                while not prompt.endswith(b"> "):
                    wait = max(0, deadline - time.monotonic())
                    self.assertTrue(select.select([master], [], [], wait)[0], prompt)
                    prompt += os.read(master, 4096)
                self.assertEqual(os.pread(audit.fileno(), 4096, 0), b"")
                scope = confirm.COPY[lang][1 if private else 0]
                labels = review.LABELS[lang]
                self.assertEqual(
                    prompt.decode().splitlines(),
                    [
                        f"{scope} · {labels[0]} {review.RESULT[lang][0]}",
                        confirm.form(lang, not private)["message"],
                        labels[1],
                        "> ",
                    ],
                )
                os.write(master, answer)
                code = proc.wait(timeout=5)
                output = b""
                while select.select([master], [], [], 0)[0]:
                    output += os.read(master, 4096)
                self.assertEqual(code, 0 if approved else 1, output)
                self.assertEqual(
                    os.pread(audit.fileno(), 4096, 0),
                    b"AS" if private and approved else b"",
                )
                result = labels[2] if approved else review.RESULT[lang][1]
                self.assertEqual(
                    output.decode().splitlines()[-1], f"{scope} · {result}"
                )
                self.assertNotRegex(output.decode(), r"MINT|TEA|100000|99000|\.db")
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()

    def test_sample_scope_and_decision_in_each_language(self):
        for lang in ("ko", "en", "ja"):
            for answer in (b"\n", b"Y\n"):
                with self.subTest(lang=lang, answer=answer):
                    self.interact(lang, answer, approved=answer == b"Y\n")

    def test_saved_watch_requires_one_clean_approval_and_stays_unchanged(self):
        files = trial.setup(self.folder)
        before = [path.read_bytes() for path in files]
        for answer in (b"\n", b"yes\n", b"Y \n", b"Y\nno\n", b"Y\n", b"y\n"):
            with self.subTest(answer=answer):
                self.interact(
                    "en", answer, private=True, approved=answer in (b"Y\n", b"y\n")
                )
                self.assertEqual([path.read_bytes() for path in files], before)

    def test_redirects_and_different_terminals_are_rejected(self):
        with terminal() as (_, first), terminal() as (_, second):
            for stdin, stdout in (
                (subprocess.PIPE, first),
                (first, subprocess.PIPE),
                (first, second),
            ):
                with self.subTest(stdin=stdin, stdout=stdout):
                    proc = subprocess.run(
                        [sys.executable, "-I", "-B", self.archive],
                        check=False,
                        cwd=self.folder,
                        env=self.env,
                        stdin=stdin,
                        stdout=stdout,
                        stderr=subprocess.PIPE,
                        timeout=5,
                    )
                    self.assertEqual(proc.returncode, 2)
                    self.assertIn(b"Use a single interactive terminal", proc.stderr)
                    self.assertFalse(proc.stdout)
