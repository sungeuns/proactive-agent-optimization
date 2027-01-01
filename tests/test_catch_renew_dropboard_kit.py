"""Run the same commands an offline kit reader would run after extracting."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from optional import catch_renew_dropboard_kit as kit
from tools import offerwatch_renew_dropboard as b


class RunKit(unittest.TestCase):
    def test_isolated(self):
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            with zipfile.ZipFile(io.BytesIO(kit.bundle())) as z:
                self.assertIsNone(z.testzip())
                self.assertEqual(len(z.namelist()), 7)
                self.assertNotIn(b"../docs/", z.read("README.ko.md"))
                z.extractall(cwd)

            def run(*args, raw=b"", status=0):
                cmd = [sys.executable, "-I", "-B", "-S", "DropBoard.pyz", *args]
                p = subprocess.run(
                    cmd,
                    input=raw,
                    cwd=cwd,
                    capture_output=True,
                    check=False,
                    timeout=15,
                )
                self.assertEqual(p.returncode, status, p.stderr[-200:])
                if status:
                    self.assertEqual((p.stdout, p.stderr), (b"", b"hold\n"))
                return p.stdout

            self.assertEqual(
                run("replay", "watch.csv", "3", raw=(cwd / "store.csv").read_bytes()),
                (cwd / "expected.json").read_bytes(),
            )
            raw = (cwd / "example.csv").read_bytes()
            run("make", raw=raw, status=2)
            site = run("make", b.APPROVE, raw=raw)
            with zipfile.ZipFile(io.BytesIO(site)) as z:
                self.assertIsNone(z.testzip())
                self.assertEqual(
                    z.read("drops.jsonl"), run("drops", b.APPROVE, raw=raw)
                )
                self.assertEqual(len(z.read("windows.jsonl").splitlines()), 5)
                self.assertEqual(len(z.read("drops.jsonl").splitlines()), 3)
            # Enrol today, using the CLI's actual clock. No historical alert for an existing offer.
            name = "local.db"
            watch = (cwd / "watch.csv").read_bytes()
            self.assertEqual(
                json.loads(run("enroll", name, raw=watch)), {"status": "watching"}
            )
            run("enroll", name, raw=watch, status=2)
            self.assertEqual(json.loads(run("pool", name)), {"status": "idle"})
            (cwd / "empty.jsonl").write_bytes(b"")
            self.assertEqual(
                json.loads(run("reserve", name, "empty.jsonl"))["cards"], []
            )
            self.assertEqual(json.loads(run("retire", name)), {"status": "retired"})
            self.assertEqual(json.loads(run("scan", name)), {"status": "retired"})
