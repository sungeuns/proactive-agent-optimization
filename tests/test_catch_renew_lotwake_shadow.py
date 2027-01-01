"""Keep independent labels, customer state and display outcomes separate."""

import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from copy import deepcopy
from pathlib import Path

from optional import catch_renew_lotwake_kit as kit
from tools import offerwatch_renew_lotwake_shadow as s


class Shadow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        samples, episodes = kit.examples()
        cls.examples = dict(zip(samples, episodes, strict=True))

    def count(self, items):
        return s.run(
            kit.CONFIG, io.BytesIO(b"".join(s.k.encode(r) + b"\n" for r in items))
        )

    def test_local_sample(self):
        result = self.count(self.examples.values())
        self.assertEqual(
            [result["eligible"], result["episodes"], result["checks"]], [7, 12, 8]
        )
        self.assertEqual([r["hit"] for r in result["results"].values()], [1, 5, 7])

    def test_unknown_is_not_a_rejection(self):
        for idx in range(3):
            row = deepcopy(self.examples["priceGap"])
            row["checks"][idx] = "unknown"
            out = self.count([row])
            self.assertEqual(out["unknown"], 1)
            self.assertEqual(out["eligible"], 0)
            self.assertEqual(
                out["results"]["history"], {"hit": 0, "false": 0, "miss": 0}
            )

    def test_wrong_current_amount(self):
        row = deepcopy(self.examples["price"])
        row["checks"][-1] -= 1
        report = self.count([row])
        for r in report["results"].values():
            self.assertEqual(r, {"hit": 0, "false": 1, "miss": 1})
        self.assertEqual(report["historyWrongTotal"], 1)

    def test_false_return(self):
        row = deepcopy(self.examples["priceGap"])
        row["checks"][1] = 292000
        report = self.count([row])
        self.assertEqual(report["eligible"], 0)
        self.assertEqual(
            report["results"]["history"], {"hit": 0, "false": 1, "miss": 0}
        )

    def test_rejects_ambiguous_histories(self):
        row = self.examples["price"]
        for key, value in (
            ("checks", [1, False, 1]),
            ("user", "u"),
            ("html", [None, 0]),
            ("observations", [row["observations"][0]] * 3),
        ):
            with self.assertRaises(ValueError):
                self.count([{**row, key: value}])
        with self.assertRaises(ValueError):
            self.count([])

    def test_omitted_probes(self):
        row = deepcopy(self.examples["foreign"])
        row["observations"][1]["probes"] = None
        report = self.count([row])
        self.assertEqual(report["checks"], 0)
        self.assertEqual(
            report["results"]["history"], {"hit": 0, "false": 0, "miss": 1}
        )


class Standalone(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.root = Path(self.t.name).resolve() / "개인 비서"
        with zipfile.ZipFile(io.BytesIO(kit.bundle())) as z:
            z.extractall(self.root)
        self.scope = "shop OW-Q OW-S local1"

    def cli(self, command, data=b""):
        p = subprocess.run(
            [sys.executable, "-I", "-B", "-S", *command.split()],
            input=data,
            cwd=self.root,
            env={"TMPDIR": str(self.root)},
            capture_output=True,
            check=True,
            timeout=10,
        )
        return p.stdout

    def test_replay(self):
        result = json.loads(
            self.cli(
                "shadow.py profiles.json", (self.root / "episodes.jsonl").read_bytes()
            )
        )
        self.assertEqual(result["results"]["history"]["hit"], 7)

    def test_clock_gate(self):
        self.cli("LotWake.pyz new-seller seller " + self.scope)
        self.cli(
            "LotWake.pyz new-reader reader local1 0",
            (self.root / "profiles.json").read_bytes(),
        )
        book = json.loads((self.root / "sample.json").read_bytes())

        def emit(i):
            v = book["priceGap"][i]
            v["observed"] = time.time_ns() // 1000000
            self.cli("LotWake.pyz seller seller", s.k.encode(v))

        emit(0)
        self.cli("LotWake.pyz wait seller reader " + self.scope + " 0")
        emit(1)
        emit(2)
        base = "LotWake.pyz watch seller reader " + self.scope + " 850 "
        expired = self.cli(base + "1", b"R")
        self.assertEqual(json.loads(expired)["visible"], {})
        self.assertEqual(os.stat(self.root / "reader").st_mode & 0o077, 0)
