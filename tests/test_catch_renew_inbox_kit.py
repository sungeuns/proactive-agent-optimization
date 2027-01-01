"""Check standalone kit integrity and paths before local browser testing."""

import io
import json
import re
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path

from optional import catch_renew_inbox_kit as kit


class InboxKit(unittest.TestCase):
    def test_corrupt_kit(self):
        data = kit.build()
        self.assertEqual(len(kit.verify(data)), 64)
        for raw in (data[:-20], data + b"extra"):
            with self.assertRaises(ValueError):
                kit.verify(raw)

    def test_repeatable_screen(self):
        html = kit.screen()
        self.assertEqual(kit.UI.read_bytes(), html)
        self.assertIn(b"connect-src 'none'", html)
        self.assertNotIn(b"/* LIBRARY */", html)
        for name in kit.SCRIPTS:
            self.assertIn(kit.source(name), html)

    def test_outputs_from_cold_kit(self):
        with (
            tempfile.TemporaryDirectory() as d,
            zipfile.ZipFile(io.BytesIO(kit.build())) as z,
        ):
            z.extractall(d)
            base = Path(d)
            for name in z.namelist():
                if name.endswith(".md"):
                    body = z.read(name).decode()
                    for link in re.findall(r"\]\(([^)]+)\)", body):
                        if link.startswith("https://"):
                            continue
                        item = (base / name).parent / link
                        self.assertTrue(
                            item.resolve().is_relative_to(base.resolve())
                            and item.is_file(),
                            link,
                        )
            result = subprocess.run(
                [
                    "node",
                    "tools/offerwatch_renew_inbox.cjs",
                    "review",
                    "examples/renew-inbox/public.json",
                    "1767571205000",
                    "5",
                    "amend",
                    "--allow-local",
                ],
                cwd=d,
                capture_output=True,
                check=True,
                input=z.read("examples/renew-inbox/watch.csv"),
                timeout=6,
            )
            self.assertEqual(result.stderr, b"")
            data = json.loads(result.stdout)
            self.assertEqual(data["sent"] + data["orders"], 0)
            self.assertEqual(data["check"], [f"WX-{n}" for n in range(105, 100, -1)])
