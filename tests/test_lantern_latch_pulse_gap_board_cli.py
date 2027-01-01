"""Run the public board commands with a new isolated zipapp process per call."""

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from optional import lantern_latch_pulse_gap_kit as kit


class BoardCLI(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name).resolve()
        archive = self.folder / kit.NAME
        archive.write_bytes(kit.build())
        with zipfile.ZipFile(archive) as package:
            for name in package.namelist():
                if name.startswith("example/"):
                    package.extract(name, self.folder)
        days = [f"example/day{i}.csv" for i in range(1, 6)]
        self.left = self.call("build", "shop", 1, *days[:3])
        self.right = self.call("build", "shop", 3, *days[2:])
        self.full = self.left + self.right
        self.start = self.seal(self.left, 3)
        self.tip = self.seal(self.full, 5)

    def call(self, *args, data=b"", reject=False):
        result = subprocess.run(
            [sys.executable, "-I", "-B", "-S", kit.NAME, *map(str, args)],
            cwd=self.folder,
            input=data,
            capture_output=True,
            check=False,
            timeout=10,
        )
        if reject:
            self.assertEqual(result.returncode, 2)
            self.assertFalse(result.stdout)
            self.assertEqual(
                result.stderr, b"Hold this input. Check the source, range and device.\n"
            )
            return
        self.assertEqual(result.returncode, 0, result.stderr[:200])
        self.assertFalse(result.stderr)
        if args[0] in ("seal", "build"):
            return result.stdout
        reply = json.loads(result.stdout)
        self.assertIs(reply["sent"], False)
        self.assertIs(reply["may_display"], False)
        return reply

    def seal(self, raw, through):
        (self.folder / "board").write_bytes(raw)
        lines = raw.splitlines()
        digest = "0" * 64
        for line in lines:
            pair = json.dumps(
                [digest, json.loads(line)["stamp"]], separators=(",", ":")
            )
            digest = hashlib.sha256(pair.encode()).hexdigest()
        token = f"{through}.{len(raw)}.{len(lines)}.{digest}"
        self.assertEqual(self.call("seal", "board"), token.encode() + b"\n")
        return token

    def enroll(self, db, day):
        self.call(
            "enroll", db, "shop", day, "example/budgets.json", f"example/day{day}.csv"
        )
        self.cursor(db, day, None, 0)

    def cursor(self, db, through, token, offset, status="saved"):
        self.assertEqual(
            self.call("cursor", db),
            {
                "status": status,
                "through": through,
                "token": token,
                "offset": offset,
                "sent": False,
                "may_display": False,
            },
        )

    def test_three_standalone_processes_commit_a_single_batch(self):
        db = "race"
        self.enroll(db, 1)
        with ThreadPoolExecutor(3) as pool:
            jobs = [
                pool.submit(self.call, "sync", db, self.tip, data=self.full)
                for _ in range(3)
            ]
            replies = [job.result() for job in jobs]
        self.assertEqual(
            sorted(r["status"] for r in replies), ["duplicate", "duplicate", "updated"]
        )
        self.assertEqual(sum(len(r["new"]) for r in replies), 3)
        self.assertEqual(len({r["receipt"] for r in replies}), 1)
        self.cursor(db, 5, self.tip, len(self.full))

    def test_rejected_single_range_retries_do_not_poison_continuation(self):
        db = "watch"
        self.enroll(db, 1)
        first = self.call("sync", db, self.start, data=self.left)
        self.assertEqual(first["new"], ["BAG", "BOOK", "TEA"])
        for through, body in ((3, self.left), (5, self.right)):
            self.call("review", db, through, data=body, reject=True)
            self.call(
                "listen", db, data=str(through).encode() + b"\t" + body, reject=True
            )
        self.cursor(db, 3, self.start, len(self.left))
        self.assertEqual(
            self.call("status", db), first | {"status": "saved", "new": []}
        )
        next_reply = self.call("sync", db, self.tip, len(self.left), data=self.right)
        self.assertEqual(next_reply["new"], ["MUG"])
        self.assertEqual(
            next_reply["pending"],
            {
                k: {"total": 99000, "seen_at": 5 if k == "MUG" else 3}
                for k in ("BAG", "BOOK", "MUG")
            },
        )
        self.assertNotEqual(first["receipt"], next_reply["receipt"])
        self.call("ack", db, 5, data=first["receipt"].encode(), reject=True)
        self.assertEqual(
            self.call("status", db), next_reply | {"status": "saved", "new": []}
        )
        self.cursor(db, 5, self.tip, len(self.full))
        duplicate = next_reply | {"status": "duplicate", "new": []}
        self.assertEqual(self.call("sync", db, self.tip, data=self.full), duplicate)
        self.assertEqual(self.call("sync", db, self.tip, len(self.full)), duplicate)
        self.call("sync", db, self.tip, len(self.left), data=self.right, reject=True)
        self.call("ack", db, 5, data=next_reply["receipt"].encode())
        self.assertEqual(
            self.call("sync", db, self.tip, data=self.full),
            duplicate | {"pending": {}, "receipt": None},
        )
        closed = self.call("withdraw", db)
        self.cursor(db, 5, None, 0, "withdrawn")
        self.assertEqual(self.call("sync", db, self.tip, data=self.full), closed)

    def test_first_full_read_at_three_boundaries_ignores_ended_entries(self):
        self.enroll("inside", 2)
        self.call("sync", "inside", self.tip, data=self.full, reject=True)
        self.cursor("inside", 2, None, 0)
        for day, expected in ((1, ["BAG", "BOOK", "MUG"]), (3, ["MUG"]), (5, [])):
            db = f"late{day}"
            self.enroll(db, day)
            reply = self.call("sync", db, self.tip, data=self.full)
            self.assertEqual(reply["new"], expected)
            self.assertEqual(sorted(reply["pending"]), expected)
            self.assertEqual(reply["status"], "saved" if day == 5 else "updated")
            self.assertEqual(reply["receipt"] is None, day == 5)
            self.cursor(db, 5, self.tip, len(self.full))

    def test_completed_single_range_cannot_become_an_unused_enrollment(self):
        db = "single"
        self.enroll(db, 1)
        first = self.call("review", db, 3, data=self.left)
        self.call("ack", db, 3, data=first["receipt"].encode())
        self.call("sync", db, self.tip, data=self.full, reject=True)
        self.cursor(db, 3, None, 0)
        self.assertEqual(self.call("review", db, 5, data=self.right)["new"], ["MUG"])

    def test_truncated_or_misaddressed_reads_leave_saved_state_untouched(self):
        db = "resume"
        self.enroll(db, 1)
        offset = len(self.left)
        self.call("sync", db, self.tip, 0, data=self.full, reject=True)
        self.call("sync", db, self.tip, offset, data=self.right, reject=True)
        first = self.call("sync", db, self.start, data=self.left)
        for args, body in (
            ((), self.full[:-1]),
            ((offset,), self.right[:-1]),
            ((offset,), b""),
            ((offset + 1,), self.right),
            ((offset,), self.full),
            ((f"0{offset}",), self.right),
        ):
            self.call("sync", db, self.tip, *args, data=body, reject=True)
        self.cursor(db, 3, self.start, offset)
        self.assertEqual(self.call("status", db)["receipt"], first["receipt"])
        self.assertEqual(
            self.call("sync", db, self.tip, data=self.full)["new"], ["MUG"]
        )
        self.call("sync", db, self.start, data=self.left, reject=True)
        self.cursor(db, 5, self.tip, len(self.full))
        (self.folder / "board").write_bytes(self.full[:-1])
        self.call("seal", "board", reject=True)
