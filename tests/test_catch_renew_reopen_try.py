"""Extract only the four handoff files. No build products or project imports in child."""

import io
import json
import os
import runpy
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from optional import catch_renew_reopen_app as reopen
from optional import catch_renew_sentry_app as sentry


class ReopenPractice(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files = {
            "OfferWatch-Reopen.pyz": reopen.package(),
            "OfferWatch-Sentry.pyz": sentry.package(),
            "offerwatch_renew_reopen_watch.py": (
                reopen.ROOT / "tools/offerwatch_renew_reopen_watch.py"
            ).read_bytes(),
            "try.py": (reopen.ROOT / "examples/renew-reopen/try.py").read_bytes(),
        }

    def test_optional_plus_filename_takes_priority(self):
        # Check package selection only. The full subprocess tests use the original.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            entry = root / "try.py"
            entry.write_bytes(self.files["try.py"])
            base = root / "OfferWatch-Reopen.pyz"
            base.write_bytes(self.files[base.name])
            self.assertEqual(runpy.run_path(str(entry))["REOPEN"], base)
            plus = root / "OfferWatch-ReopenPlus.pyz"
            plus.touch()
            self.assertEqual(runpy.run_path(str(entry))["REOPEN"], plus)

    def test_shared_tools_are_byte_identical(self):
        with (
            zipfile.ZipFile(io.BytesIO(self.files["OfferWatch-Reopen.pyz"])) as r,
            zipfile.ZipFile(io.BytesIO(self.files["OfferWatch-Sentry.pyz"])) as s,
        ):
            common = set(r.namelist()) & set(s.namelist())
            self.assertIn("tools/offerwatch_renew_runner.py", common)
            for name in common - {"__main__.py"}:
                self.assertEqual(r.read(name), s.read(name), name)

    def invoke(self, *args):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            for name, content in self.files.items():
                archive.writestr(name, content)
        with tempfile.TemporaryDirectory(prefix="비서 한글 실습 ") as home:
            root = Path(home).resolve()
            folder = root / "한도 다시 확인"
            folder.mkdir(mode=0o700)
            with zipfile.ZipFile(buffer) as archive:
                archive.extractall(folder)
            proc = subprocess.run(
                [sys.executable, "-I", "-B", "-S", folder / "try.py", *args],
                cwd=root,
                stdin=subprocess.DEVNULL,
                env={**os.environ, "TMPDIR": str(root)},
                capture_output=True,
                check=False,
                text=True,
                timeout=22,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(proc.stderr, "")
            self.assertEqual(list(root.iterdir()), [folder])
            self.assertEqual(
                {p.name: p.read_bytes() for p in folder.iterdir()}, self.files
            )
            return proc.stdout

    def test_offline_practice(self):
        data = json.loads(self.invoke("--json"))
        self.assertIs(data["simulation"], True)
        self.assertEqual((data["alerts"], data["orders"]), (0, 0))
        expected = [
            ("same", 100000, "ask", 100000, "ready", "ready"),
            ("higher", 100001, "skip", None, "not_requested", "empty"),
            ("cart_higher", 100000, "ask", 100001, "skip", "empty"),
        ]
        keys = ("case", "public_total", "decision", "cart_total", "cart", "inbox")
        for row, want in zip(data["cases"], expected, strict=True):
            self.assertEqual(tuple(row[k] for k in keys), want)
            self.assertEqual(row["revisions"], [3, 4])
            self.assertEqual((row["reads"], row["updates"]), (2, 1))
            self.assertGreaterEqual(row["after_expiry_ms"], 950)
            self.assertLess(row["after_expiry_ms"], 4000)

    def test_human_readable_entrypoint(self):
        output = self.invoke()
        self.assertIn("공개 배송비 1원 인상", output)
        self.assertIn("모의 카트에서만 1원 인상", output)
        self.assertIn("카트 생략", output)
        self.assertEqual(output.count("표시 후보"), 1)
        self.assertEqual(output.count("보류"), 2)
        self.assertIn("실제 표시나 주문 없이", output)
