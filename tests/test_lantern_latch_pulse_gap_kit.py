"""Drive the standalone Gap archive through real pipes in a private directory."""

import json
import os
import select
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from contextlib import closing, contextmanager
from pathlib import Path

from optional import lantern_latch_pulse_gap_kit as kit

COMMAND = [sys.executable, "-I", "-B", "-S", kit.NAME]
ERROR = b"Hold this input. Check the source, range and device.\n"
DEVICE = "watch.db"
DAY = [f"example/day{n}.csv" for n in range(1, 6)]
BUDGETS = "example/budgets.json"
EXPECTED = ["BAG", "BOOK", "MUG"]


class GapKitTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.blob = kit.build()
        kit.verify(cls.blob)

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name).resolve()
        self.bundle = self.folder / kit.NAME
        self.bundle.write_bytes(self.blob)

    def invoke(self, *args, data=b"", reject=False):
        result = subprocess.run(
            [*COMMAND, *args],
            input=data,
            cwd=self.folder,
            capture_output=True,
            check=False,
            timeout=10,
        )
        if reject:
            self.assertEqual(result.returncode, 2)
            self.assertEqual(result.stderr, ERROR)
        else:
            self.assertEqual(result.returncode, 0, result.stderr[:300])
            self.assertFalse(result.stderr)
        return result.stdout

    def refuse(self, *args, data=b""):
        self.assertEqual(self.invoke(*args, data=data, reject=True), b"")

    def decode(self, raw):
        self.assertTrue(raw.endswith(b"\n"))
        self.assertEqual(raw.count(b"\n"), 1)
        doc = json.loads(raw)
        self.assertIs(doc["sent"], False)
        self.assertIs(doc["may_display"], False)
        return doc

    def watch(self, *args, data=b""):
        return self.decode(self.invoke(*args, data=data))

    def merchant(self):
        with zipfile.ZipFile(self.bundle) as package:
            for member in [*DAY, BUDGETS]:
                package.extract(member, self.folder)
        self.left = self.invoke("build", "shop", "1", *DAY[:3])
        self.right = self.invoke("build", "shop", "3", *DAY[2:])
        for name, body in (("first.json", self.left), ("second.json", self.right)):
            (self.folder / name).write_bytes(body)
        self.full = self.invoke("merge", "first.json", "second.json")

    def enroll(self, device=DEVICE, budgets=BUDGETS):
        reply = self.watch("enroll", device, "shop", "1", budgets, DAY[0])
        self.assertEqual((reply["status"], reply["through"]), ("enrolled", 1))
        self.assertEqual(
            (reply["new"], reply["pending"], reply["receipt"]), ([], {}, None)
        )
        self.assertEqual((self.folder / device).stat().st_mode & 0o777, 0o600)

    @contextmanager
    def listener(self, stdout=subprocess.PIPE):
        with subprocess.Popen(
            [*COMMAND, "listen", DEVICE],
            cwd=self.folder,
            stdin=subprocess.PIPE,
            stdout=stdout,
            stderr=subprocess.PIPE,
            bufsize=0,
        ) as proc:
            try:
                yield proc
            finally:
                if proc.poll() is None:
                    proc.kill()
                proc.wait(timeout=5)

    def send(self, proc, frame):
        self.assertEqual(proc.stdin.write(frame), len(frame))
        proc.stdin.flush()
        raw = b""
        limit = time.monotonic() + 8
        while not raw.endswith(b"\n"):
            ready, _, _ = select.select(
                [proc.stdout], [], [], max(0, limit - time.monotonic())
            )
            self.assertTrue(ready, "Expected a flushed response with stdin still open")
            part = os.read(proc.stdout.fileno(), 4096)
            self.assertTrue(part)
            raw += part
        self.assertIsNone(proc.poll())
        return self.decode(raw)

    def test_journal_and_full_examples_agree_without_advancing_on_errors(self):
        self.merchant()
        self.enroll()
        name = "example/changes.csv"
        with zipfile.ZipFile(self.bundle) as package:
            changes = package.read(name)
            package.extract(name, self.folder)
        self.assertEqual(len(changes.splitlines()), 7)

        def publish(count, reject=False):
            return self.invoke(
                "events", "shop", "1", count, DAY[0], name, DAY[-1], reject=reject
            )

        full = publish("6")
        self.assertEqual(full, self.full)
        for value in ("06", "+6", "0", "5", "7", "-6", "500001"):
            self.assertEqual(publish(value, reject=True), b"")
        (self.folder / name).write_bytes(b"\n".join(changes.splitlines()[:-1]))
        self.assertEqual(publish("6", reject=True), b"")
        self.assertEqual(self.watch("status", DEVICE)["through"], 1)
        self.assertEqual(self.watch("review", DEVICE, "5", data=full)["new"], EXPECTED)
        (self.folder / name).write_bytes(changes.splitlines()[0] + b"\n")
        (self.folder / DAY[-1]).write_bytes(
            (self.folder / DAY[0]).read_bytes().replace(b"01-01T", b"01-05T")
        )
        self.assertEqual(
            publish("0"), self.invoke("build", "shop", "1", DAY[0], DAY[-1])
        )

    def test_reproducible_release_and_private_demo(self):
        self.assertEqual(self.blob, kit.build())
        with self.assertRaises(ValueError):
            kit.verify(self.blob + b"?")
        with zipfile.ZipFile(self.bundle) as package:
            self.assertIsNone(package.testzip())
            self.assertEqual(package.namelist(), sorted(set(package.namelist())))
            self.assertEqual(package.read("START.ko.md"), kit.GUIDE.read_bytes())
            for name in package.namelist():
                self.assertFalse(Path(name).is_absolute() or ".." in Path(name).parts)
                self.assertFalse(name.startswith("optional/"))
        result = self.watch("demo")
        self.assertEqual(list(self.folder.iterdir()), [self.bundle])
        self.assertEqual(result["status"], "demo")
        self.assertEqual(result["through"], 5)
        self.assertEqual(result["current_only_100000"], ["BAG", "MUG"])
        self.assertEqual(result["recheck"], {"100000": EXPECTED, "112000": []})
        self.merchant()
        self.assertEqual(result["public_bytes"], len(self.full.removesuffix(b"\n")))
        self.assertEqual(self.full, self.invoke("build", "shop", "1", *DAY))
        self.assertEqual(self.full.count(b"\n"), 1)
        public = json.loads(self.full)
        self.assertEqual(set(public), {"doc", "stamp"})
        self.assertEqual(
            set(public["doc"]),
            {"v", "series", "identity", "first", "last", "high", "prices"},
        )
        self.assertNotIn(b"100000", self.full)
        self.assertEqual(public["doc"]["high"]["BOOK"], 110000)
        self.assertEqual(public["doc"]["prices"]["BOOK"], 99000)
        self.enroll()
        (self.folder / "other.json").write_text('{"BOOK":112000}')
        self.enroll("other.db", "other.json")
        actual = self.watch("review", DEVICE, "5", data=self.full)
        self.assertEqual(actual["new"], EXPECTED)
        self.assertEqual(
            actual["pending"], {k: {"seen_at": 5, "total": 99000} for k in EXPECTED}
        )
        self.assertEqual(
            self.watch("review", "other.db", "5", data=self.full)["pending"], {}
        )

    def test_listener_flushes_without_eof_and_rejects_stale_receipts(self):
        self.merchant()
        self.enroll()
        with self.listener() as proc:
            first = self.send(proc, b"3\t" + self.left)
            self.assertEqual(first["new"], ["BAG", "BOOK", "TEA"])
            duplicate = self.send(proc, b"3\t" + self.left)
            self.assertEqual(duplicate, first | {"new": [], "status": "duplicate"})
            final = self.send(proc, b"5\t" + self.right)
            self.assertEqual(final["new"], ["MUG"])
            self.assertEqual(
                final["pending"],
                {
                    k: {"total": 99000, "seen_at": 5 if k == "MUG" else 3}
                    for k in EXPECTED
                },
            )
            self.assertNotEqual(first["receipt"], final["receipt"])
            out, err = proc.communicate(timeout=8)
            self.assertEqual((proc.returncode, out, err), (0, b"", b""))
        stale = first["receipt"].encode()
        self.refuse("ack", DEVICE, "3", data=stale)
        self.refuse("ack", DEVICE, "5", data=stale)
        self.refuse("review", DEVICE, "5", data=self.full)
        self.assertEqual(
            self.watch("status", DEVICE), final | {"new": [], "status": "saved"}
        )

    def test_kill_after_sql_commit_before_any_reply_can_escape(self):
        self.merchant()
        self.enroll()
        # Fill a pipe before launch. The child cannot write even its first reply.
        reader, writer = os.pipe()
        with (
            os.fdopen(reader, "rb") as output,
            os.fdopen(writer, "wb", buffering=0) as sink,
        ):
            os.set_blocking(writer, False)
            filled = 0
            while True:
                try:
                    filled += os.write(writer, b"!" * 65536)
                except BlockingIOError:
                    break
            os.set_blocking(writer, True)
            self.assertGreater(filled, 0)
            with self.listener(sink) as proc:
                sink.close()
                frame = b"5\t" + self.full
                self.assertEqual(proc.stdin.write(frame), len(frame))
                proc.stdin.flush()
                # Observe a committed revision on an independent read-only connection.
                uri = (self.folder / DEVICE).as_uri() + "?mode=ro"
                deadline = time.monotonic() + 8
                with closing(sqlite3.connect(uri, uri=True, timeout=2)) as db:
                    while True:
                        row = db.execute("SELECT state FROM pulse").fetchone()
                        if json.loads(row[0])["through"] == 5:
                            break
                        self.assertIsNone(proc.poll())
                        self.assertLess(
                            time.monotonic(), deadline, "No committed review"
                        )
                        time.sleep(0.01)
                self.assertIsNone(proc.poll())
                proc.kill()
                self.assertLess(proc.wait(timeout=5), 0)
                self.assertEqual(proc.stderr.read(), b"")
            self.assertEqual(output.read(), b"!" * filled)
        saved = self.watch("status", DEVICE)
        self.assertEqual((saved["through"], saved["new"]), (5, []))
        self.assertEqual(
            saved["pending"], {k: {"total": 99000, "seen_at": 5} for k in EXPECTED}
        )
        self.assertRegex(saved["receipt"], r"^[0-9a-f]{32}$")
        retry = self.watch("listen", DEVICE, data=frame)
        self.assertEqual(retry, saved | {"status": "duplicate"})
        receipt = saved["receipt"].encode() + b"\n"
        for _ in range(2):
            ack = self.watch("ack", DEVICE, "5", data=receipt)
            self.assertEqual(
                ack, saved | {"status": "acknowledged", "pending": {}, "receipt": None}
            )
        self.assertEqual(
            self.watch("listen", DEVICE, data=frame), ack | {"status": "duplicate"}
        )
        self.assertEqual(self.watch("status", DEVICE), ack | {"status": "saved"})

    def test_partial_frame_and_bad_prefix_stop_before_next_update(self):
        self.merchant()
        self.enroll()
        first = b"3\t" + self.left
        second = b"5\t" + self.right
        partial = self.invoke("listen", DEVICE, data=first + second[:-1], reject=True)
        committed = self.decode(partial)
        self.assertEqual(committed["through"], 3)
        for invalid in (
            b"05\t" + self.right,
            b"4\t" + self.right,
            b"5\t\t" + self.right,
            b"5\tCONFIDENTIAL\n",
            b"\xff\t" + self.right,
            b"5\t" + self.right[:-12] + b"\n",
            b"5\t" + b"x" * (2 * 1024 * 1024 + 16) + b"\n",
        ):
            self.refuse("listen", DEVICE, data=invalid + second)
        self.assertEqual(
            self.watch("status", DEVICE), committed | {"status": "saved", "new": []}
        )
        self.assertEqual(self.watch("listen", DEVICE, data=second)["new"], ["MUG"])

    def test_receipts_belong_to_one_device_and_withdrawal_persists(self):
        self.merchant()
        self.enroll()
        self.enroll("other.db")
        a, b = [
            self.watch("review", db, "5", data=self.full) for db in (DEVICE, "other.db")
        ]
        self.assertNotEqual(a["receipt"], b["receipt"])
        self.refuse("ack", DEVICE, "5", data=b["receipt"].encode())
        self.assertEqual(self.watch("status", DEVICE)["pending"], a["pending"])
        closed = self.watch("withdraw", DEVICE)
        self.assertEqual(
            closed,
            a | {"status": "withdrawn", "receipt": None, "pending": {}, "new": []},
        )
        self.assertEqual(self.watch("withdraw", DEVICE), closed)
        self.assertEqual(
            self.watch("ack", DEVICE, "5", data=a["receipt"].encode()), closed
        )
        self.assertEqual(
            self.watch("listen", DEVICE, data=(b"5\t" + self.full) * 2), closed
        )
        self.refuse("enroll", DEVICE, "shop", "1", BUDGETS, DAY[0])
        self.assertEqual(self.watch("status", DEVICE), closed)
        self.assertEqual(
            self.watch("status", "other.db"), b | {"status": "saved", "new": []}
        )

    def test_invalid_seller_and_private_inputs_fail_without_disclosure(self):
        self.merchant()
        self.refuse("build", "shop", "1", DAY[0])
        self.refuse("build", "shop", "1", DAY[1], DAY[0])
        self.refuse("merge", "second.json", "first.json")
        self.refuse("merge", "first.json")
        self.refuse("status", "MISSING.db")
        self.assertFalse((self.folder / "MISSING.db").exists())
        (self.folder / "limits.json").write_text('{"BOOK":100000,"BOOK":100001}')
        self.refuse("enroll", DEVICE, "shop", "1", "limits.json", DAY[0])
        self.assertFalse((self.folder / DEVICE).exists())
        self.enroll()
        self.refuse("review", DEVICE, "5", data=self.right)
        self.refuse(
            "review", DEVICE, "5", data=self.full.replace(b"99000", b"98000", 1)
        )
        self.assertEqual(self.watch("status", DEVICE)["through"], 1)
