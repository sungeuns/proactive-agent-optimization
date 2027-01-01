"""Exercise a clean offline ZIP, journal checks and measured evidence."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from optional import lantern_sprint_kit as kit
from optional import lantern_sprint_trial as trial
from tools import lantern_sprint as audit


class SellerAudit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.record = trial.load("repeat")["record"]
        cls.log = trial.archive(cls.record)

    def test_portable_log_and_agent_from_same_execution(self):
        web, body = kit.build()
        with (
            tempfile.TemporaryDirectory() as tmp,
            zipfile.ZipFile(io.BytesIO(body)) as z,
        ):
            self.assertIsNone(z.testzip())
            z.extractall(tmp)
            root = Path(tmp) / kit.NAME
            self.assertEqual(web, (root / kit.WEB).read_bytes())
            self.assertEqual((root / "route.jsonl").read_bytes(), self.log)
            self.assertEqual(
                json.loads((root / "example.json").read_bytes())["updates"],
                [r["notice"][1] for r in self.record["rows"] if r["notice"][1]],
            )
            self.assertNotIn("## 저장소에서 재현하기", (root / kit.REPORT).read_text())

            def invoke(name, *args, data=b"", ok=True):
                proc = subprocess.run(
                    [
                        sys.executable,
                        "-I",
                        "-B",
                        root / f"tools/lantern_{name}.py",
                        *args,
                    ],
                    input=data,
                    cwd=tmp,
                    capture_output=True,
                    check=False,
                    timeout=15,
                )
                if ok:
                    self.assertEqual((proc.returncode, proc.stderr), (0, b""))
                    return proc.stdout
                self.assertEqual((proc.returncode, proc.stdout), (2, b""))
                self.assertNotIn(b"LOC01", proc.stderr)
                self.assertNotIn(b"Traceback", proc.stderr)

            self.assertEqual(
                json.loads(invoke("sprint", data=self.log)),
                {
                    "events": 25,
                    "drops": 14,
                    "adds": [24, 14],
                    "calls": [72, 52],
                    "boots": [63, 39],
                    "tenfold_adds": False,
                },
            )
            self.assertEqual(
                invoke("sprint", "--counts", data=self.log),
                b"0,1,1,1,0,1,0,1,0,0,1,0,1,0,3,2,2,2,0,4,0,0,2,2,0\n",
            )
            for params, n in (([], 6), (["--miss"], 9)):
                self.assertEqual(
                    len(
                        json.loads(invoke("flash_demo", "63122", "100000", *params))[
                            "matches"
                        ]
                    ),
                    n,
                )
            for tail in (
                b"{}\n",
                b"null\n",
                b"LOC01\n",
                b'{"seq":1,"seq":1}\n',
                b"x" * 32768,
            ):
                invoke("sprint", "--counts", data=self.log + tail, ok=False)

    def test_complete_historical_log_only(self):
        lines = self.log.splitlines(keepends=True)
        for data in (
            b"",
            self.log[:-1],
            b"".join(lines[1:]),
            self.log + lines[-1],
            lines[0] + lines[2],
            lines[0] + lines[1].replace(b"LOC01", b"LOC02"),
            lines[0] + lines[1].replace(b"100000", b"100001"),
        ):
            with self.assertRaises(ValueError):
                audit.counts(io.BytesIO(data))
        self.assertEqual(
            audit.counts(io.BytesIO(self.log)),
            audit.counts(io.BytesIO(trial.archive(trial.warm.load()["record"]))),
        )
        for n in ([], [True], [13], [-1], [1.0], [0] * 10001):
            with self.assertRaises(ValueError):
                audit.estimate(n)
        for seq, win in (
            ([0], False),
            ([0, 10], True),
            ([12, 7], False),
            ([12, 8], True),
        ):
            self.assertEqual(audit.estimate(seq)["tenfold_adds"], win)

    def test_independent_cart_rejection(self):
        doc = trial.load("scale")
        proof = doc["rows"][5][-1][1][1][1]
        proof["cart"]["packages"][0]["rates"][0]["rate_id"] = "flat_rate:8"
        with self.assertRaises(ValueError):
            trial.scaling(doc)

    def test_display_budgets(self):
        data = trial.comparison()
        for key, observed in data.items():
            self.assertEqual(
                observed["first_before"]["1000"], 0 if key == "parallel" else 15
            )
            self.assertEqual(observed["closed_before"]["1000"], 0)
            self.assertEqual(observed["counts"]["screens"], 15)
            self.assertEqual(observed["counts"]["ready"], 250)
