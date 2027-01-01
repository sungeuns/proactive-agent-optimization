"""Validate measured evidence and the same extracted package available to operators."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from optional import catch_renew_evidence as study
from optional import catch_renew_evidence_kit as kit


class EvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = study.run()

    def test_exact_replay(self):
        self.assertEqual(self.data, json.loads(study.OUT.read_bytes()))
        self.assertEqual(sum(x["n"] for x in self.data["lanes"]), 396)
        self.assertEqual(sum(x["original"] for x in self.data["lanes"]), 274)
        for g in self.data["lanes"]:
            for variant, r in g["results"].items():
                with self.subTest(run=g["run"], lane=g["lane"], variant=variant):
                    self.assertEqual(r["shown"] + r["miss"] + r["unknown"], g["n"])
                    self.assertEqual(sum(r["reasons"].values()), g["n"])

    def test_first_three_runs(self):
        totals = self.data["totals"]
        self.assertEqual(totals["observed"], {"shown": 271, "miss": 122, "unknown": 3})
        for name in ("device0", "device20", "device100"):
            self.assertEqual(totals[name], totals["observed"])
        self.assertEqual(totals["offset20"]["unknown"], 120)
        self.assertEqual(totals["offset100"]["unknown"], 274)
        self.assertEqual(totals["oneWon"]["miss"], 396)
        self.assertEqual(totals["noScreen"]["unknown"], 384)
        self.assertEqual(totals["receiptsOnly"]["unknown"], 384)

    def test_separate_followup(self):
        r = self.data["followup"]
        self.assertEqual(r["excluded_measure_runs"], 2)
        self.assertEqual(len(r["second_run_unreadable"]), 2)
        self.assertEqual(r["totals"]["device100"], [90, 54, 0])
        self.assertEqual(r["totals"]["offset100"], [0, 54, 90])
        for category, expected in [
            ("ordinary", [18, 17, 18, 17]),
            ("slow", [0, 10, 0, 10]),
        ]:
            self.assertEqual([row[0] for row in r[category]["device100"]], expected)
        self.assertEqual(
            self.data["device100_bytes"], {"raw": 1875603, "compact": 46473}
        )

    def test_kit(self):
        payload = kit.sample()
        archive = kit.bundle(payload)
        self.assertEqual(kit.page(payload, archive), kit.PAGE.read_bytes())
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "알림 실습"

            with zipfile.ZipFile(io.BytesIO(archive)) as z:
                self.assertIsNone(z.testzip())
                self.assertEqual(len(z.namelist()), 10)
                z.extractall(base)

            def call(*args):
                return subprocess.check_output(args, cwd=base, timeout=15)

            self.assertIn(b"passed", call("node", "check.cjs"))
            self.assertEqual(
                call(
                    sys.executable, "-B", "catch_renew_evidence_join.py", "--self-test"
                ),
                b"ok\n",
            )
            cli = ["node", study.CLI.name]
            inputs = ["store.json", "evidence.json"]
            raw = call(*cli, *inputs)
            self.assertEqual(json.loads(raw)["status"], "possible")
            self.assertNotIn(b"TRIAL001", raw)
            packed = call(*cli, "--compact", *inputs)
            self.assertLess(len(packed), (base / "evidence.json").stat().st_size)
            (base / "private.json").write_bytes(packed)
            self.assertEqual(call(*cli, "store.json", "private.json"), raw)
            for args in (
                [],
                inputs[::-1],
                ["private-path", "store.json"],
                [".", "evidence.json"],
            ):
                result = subprocess.run(
                    [*cli, *args],
                    cwd=base,
                    check=False,
                    capture_output=True,
                    timeout=15,
                )
                self.assertEqual(result.returncode, 2)
                self.assertFalse(result.stdout)
                self.assertNotIn(b"private-path", result.stderr)
                self.assertNotIn(str(base).encode(), result.stderr)
