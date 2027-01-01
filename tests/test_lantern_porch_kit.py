"""The small checkout exercise runs from an extracted copy without the full lab."""

import io
import json
import re
import subprocess
import tempfile
import unittest
import zipfile
from collections import Counter
from pathlib import Path

from optional import lantern_porch_kit as kit


class Portable(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.payload = kit.package()

    def test_inputs_and_outcomes(self):
        with zipfile.ZipFile(io.BytesIO(self.payload)) as z:
            body = z.read(kit.NAME + "/inputs.json")
            outputs = json.loads(z.read(kit.NAME + "/expected.json"))
        self.assertEqual(
            Counter(outputs),
            {
                "within": 8,
                "over": 8,
                "address": 16,
                "quantity": 8,
                "stock": 8,
                "withdrawn": 4,
            },
        )
        doc = kit.p.load()
        for row in doc["rows"]:
            self.assertNotIn(row["before"]["code"].lower().encode(), body.lower())
        for case, result in zip(json.loads(body), outputs, strict=True):
            if result == "withdrawn":
                self.assertEqual(case, {"permitted": False})
                continue
            self.assertEqual(case["start"], 0)
            self.assertTrue(0 < case["now"] <= 5000)
            self.assertTrue(case["now"] + 600 <= case["until"] <= 31000)
            self.assertEqual(case["expected"], "sample")
            self.assertEqual(case["data"]["code"], "sample")
            self.assertEqual(case["data"]["destination"], case["same"])

    def test_replay_and_mismatch(self):
        self.assertEqual(kit.package(), self.payload)
        with (
            tempfile.TemporaryDirectory() as base,
            zipfile.ZipFile(io.BytesIO(self.payload)) as z,
        ):
            self.assertIsNone(z.testzip())
            self.assertEqual(len(z.namelist()), 8)
            z.extractall(base)
            folder = Path(base) / kit.NAME
            for name in re.findall(
                r"\]\(([^)]+)\)", (folder / "START.ko.md").read_text()
            ):
                self.assertTrue((folder / name).is_file(), name)

            def replay():
                return subprocess.run(
                    ["node", "replay.cjs"],
                    cwd=folder,
                    capture_output=True,
                    check=False,
                    timeout=15,
                )

            first = replay()
            self.assertEqual(first.returncode, 0, first.stderr)
            self.assertIn(b"52", first.stdout)
            target = folder / "inputs.json"
            values = json.loads(target.read_bytes())
            values[0]["total"] = 0
            target.write_bytes(kit.encode(values))
            self.assertNotEqual(replay().returncode, 0)
