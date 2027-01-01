"""Check the embedded pilot and run the seller tool in a separate interpreter."""

import base64
import io
import json
import re
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from optional import catch_renew_encore_kit as kit


class EncoreKit(unittest.TestCase):
    def test_offline_archive(self):
        self.assertEqual(kit.WEB.read_bytes(), kit.page(kit.bundle()))
        blob = re.search(rb'const bundle = "([A-Za-z0-9+/=]+)";', kit.WEB.read_bytes())[
            1
        ]
        with zipfile.ZipFile(io.BytesIO(base64.b64decode(blob))) as z:
            self.assertIsNone(z.testzip())
            self.assertNotIn(b"href=", z.read("실습.html"))
            self.assertEqual(z.read("agent.cjs"), kit.source(kit.CLI))
            self.assertEqual(
                z.read("current.csv"), kit.source(kit.EX + "woo/current.csv")
            )

    def test_separate_approvals(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            zipfile.ZipFile(io.BytesIO(kit.bundle())) as z,
        ):
            z.extractall(tmp)
            base = Path(tmp)
            files = ["before.csv", "after.csv", "current.csv"]
            for name in files:
                (base / name).chmod(0o600)

            def run(folder):
                return subprocess.run(
                    [sys.executable, "-I", "-B", "-S", "split.pyz", *files, folder],
                    cwd=tmp,
                    check=False,
                    capture_output=True,
                )

            p = run("out")
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(
                json.loads(p.stdout),
                {"kept.csv": 15, "fresh.csv": 1, "history.csv": 60},
            )
            saved = (base / "out/history.csv").read_bytes()
            self.assertNotIn(b"SKU-015", saved)
            self.assertNotIn(b"SKU-NEW", saved)
            self.assertIn(b"SKU-NEW", (base / "out/fresh.csv").read_bytes())
            self.assertNotEqual(run("out").returncode, 0)
            self.assertEqual((base / "out/history.csv").read_bytes(), saved)
            (base / files[1]).chmod(0o644)
            self.assertNotEqual(run("no").returncode, 0)
            self.assertFalse((base / "no").exists())

    def test_report(self):
        report = json.loads(kit.source("results/measured/catch-renew-encore.json"))
        cases = report["exhaustive"]
        self.assertEqual(cases["comparisons"], 49152)
        for name, count in [("one", 17081), ("two", 6585)]:
            self.assertEqual(cases[name]["both"], [count, count])
            self.assertEqual(cases[name]["over"], 0)
        self.assertEqual(cases["two"]["last"], [0, 0])
        self.assertEqual(cases["two"]["lastPair"], [2816, 2816])
        self.assertEqual(len(report["sizes"]), 20)
        self.assertEqual(len(report["woo"]["ids"]), 8)
