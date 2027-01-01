"""Simulated clock edges, portable updates and a cold, extracted pilot."""

import json
import subprocess
import sys
import unittest
import zipfile
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from optional import catch_renew_gather_kit as kit
from tools import offerwatch_renew_gather as timing
from tools import offerwatch_renew_gather_updates as u
from tools.offerwatch_renew_choice import validate


class Timing(unittest.TestCase):
    def test_default(self):
        rows = timing.parse(timing.EXAMPLE.encode())
        out = [timing.run(rows, m) for m in timing.METHODS]
        for col, expected in (
            ("correct", [37, 64, 64, 64]),
            ("requests", [38, 34, 13, 1]),
            ("finish", [1026, 948, 947, 102]),
        ):
            self.assertEqual([r[col] for r in out], expected)
        self.assertEqual(timing.run(rows, "wait", 0), out[1])

    def test_exclusive(self):
        rows = timing.parse(
            (timing.HEADER + "\nA,0,27,\nB,0,30,\nC,5,40,5\nD,5,40,\n").encode()
        )
        self.assertEqual(timing.run(rows, "one")["correct"], 0)
        self.assertEqual(timing.run(rows, "board")["wrong"], 1)
        self.assertEqual(timing.run(rows, "board")["correct"], 1)
        self.assertEqual(timing.run(rows, "drain")["wrong"], 0)
        self.assertEqual(timing.run(rows, "wait", 500)["requests"], 0)

    def test_invalid(self):
        original = timing.EXAMPLE.encode()
        for raw in (
            original + original.splitlines(True)[1],
            original[:25],
            original.replace(b",0,1000,", b",0,1000,1"),
            b" " * 65537,
        ):
            with self.assertRaises(ValueError):
                timing.parse(raw)
        for w in (False, -1, 501):
            with self.assertRaises(ValueError):
                timing.run([], "wait", w)


class Updates(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.a, cls.b, cls.c = kit.snapshots().values()
        cls.latest = u.head(cls.c, 100, 150)
        cls.patch = u.changes(cls.b, cls.c)

    def test_roundtrip(self):
        for i, (old, new) in enumerate(((self.a, self.b), (self.b, self.c)), 2):
            marker = u.head(new, i, i + 2)
            self.assertEqual(u.merge(old, u.changes(old, new), marker, i), new)
            watch = json.loads(u.project(new, marker, i + 1))
            validate(watch)
            self.assertEqual(watch[0]["at"], i)
            rows = {v["sku"]: v for v in watch[0]["items"]}
            self.assertEqual(rows["OW-C"]["available"], i == 3)
            self.assertEqual(rows["OW-F"]["price"], 100000 + (i == 2))
        self.assertEqual(set(u.unpack(self.patch)["changes"]), {"OW-C", "OW-F"})

    def test_reject_stale_and_wrong(self):
        for old, marker, now in (
            (self.a, self.latest, 100),
            (self.c, self.latest, 100),
            (self.b, self.latest, 99),
            (self.b, self.latest, 150),
            (self.b, u.head(self.b, 100, 150), 100),
        ):
            with self.assertRaises(ValueError):
                u.merge(old, self.patch, marker, now)
        for now in (99, 150, True, 104.0):
            with self.assertRaises(ValueError):
                u.project(self.c, self.latest, now)
        with self.assertRaises(ValueError):
            u.changes(self.a, self.c)

    def test_partial_and_extra_changes(self):
        for change in (
            {"OW-C": [96000, 4000, 0, 1, 0]},
            {"OW-F": [96000, 4000, 0, 1, 0]},
            {"OW-C": [96000, 4000, False, 1, 0], "OW-F": [96000, 4000, 0, 1, 0]},
            {"other": [1, 1, 1, 1, 0]},
            [],
            {},
        ):
            with self.assertRaises(ValueError):
                u.merge(
                    self.b,
                    u.pack({**u.unpack(self.patch), "changes": change}),
                    self.latest,
                    100,
                )
        with self.assertRaises(ValueError):
            u.merge(self.b, b'{"changes":{},' + self.patch[1:], self.latest, 100)
        with self.assertRaises(ValueError):
            u.merge(
                self.b,
                self.patch,
                self.latest.replace(b'"revision":3', b'"revision":3.0'),
                100,
            )

    def test_bad_sales_rows(self):
        for old, new in (
            (b"04524", b"4524"),
            (b"04524", b"00000"),
            (b"OW-A", b"ow-b"),
            (b"r2", b"r02"),
            (b"r2", b"r3"),
            (b",4000,", b",4e3,"),
            (b",1,0\n", b",1,2\n"),
            (b"OW-A", b"=1+1"),
            (b"96000", b"999999999"),
        ):
            with self.assertRaises(ValueError):
                u.catalog(self.b.replace(old, new, 1))
        for after in (
            self.c.replace(b"04524", b"01234"),
            self.c.replace(b"OW-A", b"other"),
            self.c.split(b"\n", 3)[0] + b"\n" + self.c.split(b"\n", 2)[2],
        ):
            with self.assertRaises(ValueError):
                u.changes(self.b, after)

    def test_normalized(self):
        head, *lines = self.b.splitlines()
        raw = b"\xef\xbb\xbf" + b"\r\n".join([head, *reversed(lines)])
        self.assertEqual(u.changes(raw, self.c), self.patch)

    def test_cli(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "직접 실행"
            with zipfile.ZipFile(BytesIO(kit.bundle())) as z:
                z.extractall(root)

            def run(script, *args, ok=True):
                result = subprocess.run(
                    [sys.executable, "-I", "-B", "-S", root / script, *args],
                    capture_output=True,
                    check=False,
                    cwd=root,
                )
                self.assertEqual(result.returncode, 0 if ok else 2, result.stderr)
                return result.stdout

            self.assertEqual(
                json.loads(run("demo.py")),
                {
                    "enrolled": 4,
                    "revoked": "OW-G",
                    "r2": ["OW-A"],
                    "r3": ["OW-A", "OW-C", "OW-F"],
                    "replayRejected": True,
                    "delivered": 0,
                    "orders": 0,
                },
            )
            self.assertEqual(run("gather.py", "--example"), timing.EXAMPLE.encode())
            self.assertEqual(
                json.loads(run("gather.py", "example.csv"))["one"]["correct"], 37
            )
            diff = run("updates.py", "diff", "r2.csv", "r3.csv")
            self.assertEqual(diff, self.patch)
            (root / "change.json").write_bytes(diff)
            (root / "head.json").write_bytes(
                run(
                    "updates.py",
                    "head",
                    "r3.csv",
                    "--issued-ms",
                    "1",
                    "--until-ms",
                    str(u.LAST_MS),
                )
            )
            self.assertEqual(
                run("updates.py", "apply", "r2.csv", "change.json", "head.json"), self.c
            )
            validate(json.loads(run("updates.py", "watch", "r3.csv", "head.json")))
            self.assertEqual(
                run(
                    "updates.py",
                    "apply",
                    "r3.csv",
                    "change.json",
                    "head.json",
                    ok=False,
                ),
                b"",
            )
