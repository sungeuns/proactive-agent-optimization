"""The portable sample must work in an empty directory without a checkout."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from optional import catch_renew_feedbridge_follow as follow
from optional import catch_renew_feedbridge_kit as kit


class Kit(unittest.TestCase):
    def test_replay_alignment(self):
        example = kit.example()
        results = json.loads(example["expected.json"])
        first = follow.main.frozen()
        expected = follow.offline(follow.inputs(first), details=True)
        for k, items in expected.items():
            self.assertEqual(
                results[k]["reads"], [[t, why] for t, _, why, _ in items if t >= 0]
            )
            self.assertEqual(
                results[k]["entries"], [t for t, _, _, hit in items if hit]
            )
        self.assertEqual(
            results["paired"]["entries"],
            [2, 11, 22, 36, 54, 63, 74, 91, 103, 113, 131, 144],
        )
        self.assertEqual(results["guard"], results["paired"])

    def test_cli(self):
        with tempfile.TemporaryDirectory() as folder:
            with zipfile.ZipFile(io.BytesIO(kit.bundle())) as z:
                self.assertEqual(len(z.infolist()), 6)
                self.assertTrue(all(Path(n).name == n for n in z.namelist()))
                files = {n: z.read(n) for n in z.namelist()}
            self.assertIn("](실습.html)", files["사용법.ko.md"].decode())
            (Path(folder) / "FeedBridge.pyz").write_bytes(files["FeedBridge.pyz"])

            def run(flag, raw, ok=True):
                p = subprocess.run(
                    [sys.executable, "-I", "-B", "-S", "FeedBridge.pyz", flag],
                    input=raw,
                    cwd=folder,
                    capture_output=True,
                    timeout=8,
                    check=False,
                )
                if ok:
                    self.assertEqual((p.returncode, p.stderr), (0, b""))
                else:
                    self.assertEqual(
                        (p.returncode, p.stdout, p.stderr), (2, b"", b"hold\n")
                    )
                return p.stdout

            self.assertEqual(
                run("--compare", files["trace.jsonl"]), files["expected.json"]
            )
            lines = list(
                map(json.loads, run("A", files["schedule.jsonl"]).splitlines())
            )
            self.assertEqual(len(lines), 151)
            self.assertTrue(lines[3]["recheck"])
            self.assertEqual(lines[3]["active"], 1)
            self.assertEqual(lines[-1]["active"], 0)
            self.assertIsNone(lines[-1]["next"])
            self.assertTrue(all(set(r) == {"recheck", "active", "next"} for r in lines))
            bad = files["trace.jsonl"].splitlines(keepends=True)
            run("--compare", b"".join(bad[:20] + bad[21:]), False)
            run("--compare", b"".join(bad + [bad[-1]]), False)
            run(
                "--compare",
                files["trace.jsonl"].replace(b'"changed":false', b'"changed":0', 1),
                False,
            )
            run(
                "--compare",
                files["trace.jsonl"].replace(b'"cap":280000', b'"cap":0', 1),
                False,
            )
