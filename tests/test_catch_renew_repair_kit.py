"""Start the actual, isolated archive, without project files at its working directory."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from optional import catch_renew_repair_kit as kit


class Portable(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.app = self.root / "새 가격표.zip"
        self.app.write_bytes(kit.package())

    def call(self, *args, data=b"", fail=False):
        proc = subprocess.run(
            [sys.executable, "-I", "-S", "-B", str(self.app), *args],
            input=data,
            cwd=self.root,
            capture_output=True,
            timeout=10,
            check=False,
        )
        if fail:
            self.assertEqual(
                (proc.returncode, proc.stdout, proc.stderr), (2, b"", b"hold\n")
            )
        else:
            self.assertEqual((proc.returncode, proc.stderr), (0, b""))
        return proc.stdout

    def test_only_self_contained_demo_and_guides(self):
        body = self.app.read_bytes()
        self.assertEqual(body, kit.package())
        with zipfile.ZipFile(io.BytesIO(body)) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(
                set(z.namelist()), set(kit.FILES) | {"__main__.py", "tools/__init__.py"}
            )
            for name in kit.FILES:
                self.assertEqual(z.read(name), (kit.ROOT / name).read_bytes())
        self.assertEqual(json.loads(self.call("demo")), kit.check(body)["demo"])

    def test_trusted_repair_and_unrecoverable_revisions(self):
        copy = self.call("example")
        full = self.call("original")
        trusted = self.root / "원본.json"
        trusted.write_bytes(full)
        fixed = self.call("recover", str(trusted), data=copy)
        self.assertEqual(fixed, self.call("publish", data=full))
        partial = self.call("publish", data=copy)
        for payload, mode, expect in (
            (partial, "strict", ["BAG"]),
            (partial, "witness", ["BAG", "PEN"]),
            (fixed, "strict", ["BAG", "CUP", "PEN"]),
        ):
            raw = self.call(mode, "1767227400000", "1767240000000", data=payload)
            self.assertEqual(json.loads(raw)["check"], expect)
        changed = json.loads(copy)
        changed[1][1][2][0][2] -= 1
        self.call("recover", str(trusted), data=json.dumps(changed).encode(), fail=True)
        trusted.write_bytes(copy)
        self.call("recover", str(trusted), data=copy, fail=True)
        trusted.write_bytes(full.replace(b"60000", b"60001"))
        self.call("recover", str(trusted), data=copy, fail=True)
