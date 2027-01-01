"""Rebuild an offline comparison. Check all agent actions against the independent store."""

import base64
import hashlib
import io
import json
import re
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from optional import lantern_flare_kit as kit


class Offline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.web, cls.archive = kit.build()

    def test_single_file(self):
        html = self.web.decode()
        (js,) = re.findall(r"<script>(.*?)</script>", html, re.DOTALL)
        sha = base64.b64encode(hashlib.sha256(js.encode()).digest()).decode()
        self.assertIn("script-src 'sha256-" + sha + "'", html)
        self.assertNotRegex(html, r'\bsrc=|href="(?!#)|__FLARE_DATA__')
        self.assertIn("connect-src 'none'", html)
        (text,) = re.findall(r"const evidence = (\{.*?\});", html)
        data = json.loads(text)
        self.assertEqual(data["history"]["all"]["copies"]["first"], 46559)
        self.assertEqual(data["history"]["without"]["coverage"]["opportunity"], 4743)
        self.assertEqual(data["batch"]["aligned_hit"], 46509)
        for row in kit.study.repeat()["rows"]:
            self.assertNotIn(row["before"]["code"].lower(), html.lower())

    def test_teaching_model_matches_measured_wakes(self):
        command = 'const m=require("./docs/lantern-flare.js");console.log(JSON.stringify(process.argv.slice(1).map(k=>m.compare(k).paths)))'
        records = kit.study.check(kit.study.repeat(), parallel=True)
        js = json.loads(
            subprocess.check_output(["node", "-e", command, *records], cwd=kit.ROOT)
        )
        for row, model in zip(records.values(), js, strict=True):
            self.assertEqual(len(model), 5)
            for scenario in model:
                for fmt in ("html_", "json_"):
                    rec = row[fmt + scenario["id"]]
                    self.assertEqual(
                        [rec["wake"], rec["display"], rec["pages"]],
                        [scenario["checks"], scenario["alertAt"], scenario["reads"]],
                    )

    def test_replay_without_original_checkout(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            zipfile.ZipFile(io.BytesIO(self.archive)) as z,
        ):
            self.assertIsNone(z.testzip())
            z.extractall(folder)
            root = Path(folder) / kit.NAME
            self.assertEqual(
                (root / "docs/lantern-flare.ko.html").read_bytes(), self.web
            )
            for name in re.findall(
                r"\]\(([^)]+)\)", (root / "START.ko.md").read_text()
            ):
                self.assertTrue((root / name).is_file(), name)

            def replay():
                return subprocess.run(
                    [sys.executable, "-I", "-B", "examples/lantern/flare.py"],
                    cwd=root,
                    capture_output=True,
                    check=False,
                    timeout=12,
                )

            p = replay()
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertIn(b"50", p.stdout)
            target = root / "store.json"
            store = json.loads(target.read_text())
            store["brief"][1] = 2
            target.write_text(json.dumps(store))
            self.assertNotEqual(replay().returncode, 0)
