"""Exercise both sides of the trial without imports from the project directory."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from optional import catch_renew_rulerelay_kit as kit


class Standalone(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = kit.bundle()
        with zipfile.ZipFile(io.BytesIO(cls.raw)) as z:
            if (
                z.testzip()
                or len(z.namelist()) != 11
                or not all(Path(n).name == n for n in z.namelist())
            ):
                raise ValueError
            cls.files = {n: z.read(n) for n in z.namelist()}

    def call(self, args, raw, ok=True):
        with tempfile.TemporaryDirectory() as folder:
            for path, data in self.files.items():
                (Path(folder) / path).write_bytes(data)
            proc = subprocess.run(
                args,
                cwd=folder,
                input=raw,
                capture_output=True,
                timeout=15,
                check=False,
            )
            self.assertEqual(
                (proc.returncode, proc.stderr), (0, b"") if ok else (2, b"hold\n")
            )
            return proc.stdout

    def cli(self, args, raw, ok=True):
        return self.call(
            [sys.executable, "-B", "-I", "-S", "RuleRelay.pyz", *args], raw, ok
        )

    def test_file_to_packet(self):
        cmd = [
            "node",
            "Export.cjs",
            "--approve-all-times",
            "Demo",
            "10",
            "2",
            "540",
            "1798675113045",
        ]
        raw = self.files["store.csv"]
        self.assertEqual(
            json.loads(self.call(cmd, raw)), json.loads(self.files["first.json"])
        )
        for c, b in [
            (cmd[:2] + cmd[3:], raw),
            (cmd, raw[:-1]),
            (cmd[:-1] + ["0"], raw),
            (cmd, b"\xff"),
            (cmd, raw + b"x" * 2097152),
        ]:
            self.assertEqual(self.call(c, b, False), b"")

    def test_replay_and_limits(self):
        trial = self.files["trial.jsonl"]
        out = self.cli(["--compare"], trial)
        self.assertEqual(out, self.files["expected.json"])
        stats = json.loads(out)
        self.assertEqual(
            [
                (k, v["reads"], v["file_reads"], len(v["entries"]))
                for k, v in stats.items()
            ],
            [
                ("always", 29, 151, 13),
                ("expiry", 26, 7, 12),
                ("fast", 30, 0, 9),
                ("hold", 24, 0, 11),
                ("paced", 30, 0, 11),
                ("quiet", 29, 31, 13),
                ("slow", 30, 0, 12),
            ],
        )
        for data in (
            trial.split(b"\n", 1)[1],
            trial.replace(b'"t":50}', b'"t":49}', 1),
            trial + b"{}\n",
            trial.replace(b'"amount":289000', b'"amount":true', 1),
        ):
            self.assertNotEqual(data, trial)
            self.assertEqual(self.cli(["--compare"], data, False), b"")

    def test_paced_and_static_file(self):
        rows = self.files["events.jsonl"]
        measured = kit.repair.frozen()["records"]
        for name, args in (("paced", ["Demo"]), ("old", ["Demo", "first.json"])):
            answers = list(map(json.loads, self.cli(args, rows).splitlines()))
            self.assertEqual(len(answers), 151)
            for ans, ref in zip(answers, measured, strict=True):
                self.assertEqual(ans["why"], ref["chosen"].get(name))
                self.assertEqual(ans["peek"], ref["status"][name]["peek"])
                self.assertGreater(ans["next"], ref["now"])

    def test_html_and_docs(self):
        self.assertEqual(self.raw, kit.bundle())
        self.assertEqual(
            self.files["RuleRelay.html"], kit.source("docs/renew-rulerelay.ko.html")
        )
        self.assertIn(b"](RuleRelay.html)", self.files["사용법.ko.md"])
        self.assertFalse(any("prior" in name for name in self.files))

    def test_repair_trace(self):
        data = kit.repair.frozen()
        report = kit.repair.score(data)
        count = 0
        for k, r in report.items():
            self.assertEqual((r["wrong"], r["late"], r["duplicates"]), ([], [], []))
            self.assertLessEqual(r["reads"], 30)
            count += len(r["hits"])
            self.assertEqual(
                len(r["hits"]), sum(k in x["view"]["seen"] for x in data["records"])
            )
        self.assertEqual(count, 116)
        for k in ("old", "both"):
            self.assertEqual(report[k], report["hold"])
        self.assertEqual(report["quiet"]["hits"], report["always"]["hits"])
        self.assertEqual(
            [e["t"] for e in data["records"] if e["status"]["quiet"]["peek"]],
            list(range(51, 63)) + list(range(101, 120)),
        )
        self.assertEqual(data["cost"]["quiet"], [33, 14427, 31, 13570])
        self.assertEqual(sum(r["packet"] is not None for r in data["records"]), 44)

    def test_repair_grid(self):
        rows = json.loads(kit.repair.OUT.read_bytes())
        self.assertEqual(rows["quiet"]["wins"], 134)
        self.assertEqual(rows["quiet"]["losses"], 0)
        self.assertEqual(rows["quiet"]["perfect"], 27)
        self.assertEqual(rows["quiet"]["range"], [10, 13])
        for k in kit.repair.NAMES:
            self.assertEqual(len(rows[k]["records"]), 150)
            self.assertTrue(
                all(
                    0 <= hits <= 13 and 0 <= uses <= 30 and 0 <= peeks <= 151
                    for hits, uses, peeks in rows[k]["records"]
                )
            )
        self.assertEqual(
            [v[:2] for v in rows["both"]["records"]],
            [v[:2] for v in rows["hold"]["records"]],
        )
