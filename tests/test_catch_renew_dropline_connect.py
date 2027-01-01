"""Run the kit exactly as distributed, without third-party modules."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from optional import catch_renew_dropline_kit as kit


class Connect(unittest.TestCase):
    def test_two_processes(self):
        with tempfile.TemporaryDirectory() as d:
            files = kit.files()
            for name, body in files.items():
                (Path(d) / name).write_bytes(body)

            def run(*args):
                return subprocess.check_output(
                    [sys.executable, "-I", "-B", "-S", *args], cwd=d, timeout=30
                )

            self.assertEqual(run("DropLine.py", "demo"), files["expected.jsonl"])
            rows = [kit.tool.decode(line) for line in run("Connect.py").splitlines()]
            self.assertEqual(
                [r["status"] for r in rows],
                [
                    "watching",
                    "high",
                    "check",
                    "hold",
                    "reserved",
                    "quiet",
                    "high",
                    "check",
                    "retired",
                    "retired",
                    "retired",
                ],
            )
            self.assertEqual([rows[i]["rev"] for i in (2, 4, 7)], [3, 3, 5])
            self.assertEqual(rows[4]["entry"], 2)
            self.assertEqual(rows[4]["amount"], 101000)
            self.assertTrue(all("cap" not in row for row in rows))
