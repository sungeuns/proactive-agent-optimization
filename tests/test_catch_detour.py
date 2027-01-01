"""The experiment keeps unavailable, late and suppressed cases in its evidence."""

import io
import json
import shlex
import subprocess
import sys
import tempfile
import unittest
import zipfile
from copy import deepcopy
from pathlib import Path

from optional import catch_detour as d
from optional import catch_detour_portal as portal


class Detour(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = d.read()
        cls.rows = d.audit(cls.doc)

    def test_factorial_and_all_outages(self):
        self.assertEqual(len(self.rows) * len(d.ARMS), 170)
        expected = {
            "normal": [4] * 5,
            "both": [0] * 5,
            "seen": [0, 10, 10, 10, 10],
            "sleep": [0, 0, 0, 10, 10],
        }
        for case, hits in expected.items():
            sample = [
                v
                for w, v in zip(self.doc["waves"], self.rows, strict=True)
                if w["case"] == case
            ]
            self.assertEqual([v["timely"] for v in d.summary(sample).values()], hits)
        for w, s in zip(self.doc["waves"], self.rows, strict=True):
            for suffix in ("", "-pair"):
                self.assertEqual(
                    s["api" + suffix]["score"]["timely"],
                    s["html" + suffix]["score"]["timely"],
                )
            if w["case"] in ("normal", "withdraw"):
                self.assertFalse(any(item.get("backup") for item in s.values()))
        summary = d.summary(self.rows[:28])
        self.assertEqual(
            [v["tls"] for v in summary.values()],
            [428066, 431628, 475088, 446498, 487198],
        )
        self.assertEqual([v["strict"] for v in summary.values()], [4, 14, 14, 24, 24])

    def test_all_frames_and_guards(self):
        stats = d.summary(self.rows)
        self.assertEqual(sum(v["samples"] for v in stats.values()), 100720)
        self.assertEqual(sum(v["covered"] for v in stats.values()), 170)
        self.assertEqual(sum(v["unavailable"] for v in stats.values()), 4)
        self.assertFalse(
            any(v["wrong"] or v["unread"] or v["duplicates"] for v in stats.values())
        )
        self.assertFalse(
            any(
                item["score"]["shown"]
                for row in self.rows[28:]
                for item in row.values()
            )
        )

    def test_mutations(self):
        original = self.doc["waves"][0]
        for name in (
            "stamp",
            "fee",
            "drop",
            "cost",
            "slot",
            "route",
            "body",
            "total",
            "dup",
            "id",
            "time",
        ):
            w = deepcopy(original)
            log = w["watches"]["api-pair"]["log"]
            issued = log[-2]
            if name == "stamp":
                w["saves"][1]["observed"] += 1
            if name == "fee":
                w["saves"][1]["cart"]["fee"] += 1
            if name == "drop":
                w["up"] = w["down"] + 10
            if name == "cost":
                w["counters"]["api-pair/backup"]["bytes"] -= 1
            if name == "slot":
                log[1]["slot"] += 1
            if name == "route":
                issued["probes"].pop(0)
            if name == "body":
                p = issued["probes"][-1]
                doc = json.loads(p["body"])
                doc["extensions"]["offerwatch-detour"]["rows"][0][2] += 1
                p["body"] = json.dumps(doc)
            if name == "total":
                issued["basket"]["total"] += 1
            if name == "dup":
                issued["repeat"] = "ready"
            if name == "id":
                issued["id"] += 1
            if name == "time":
                frames = d.signal.expand(w["frames"])
                frames["api-pair"]["ms"] += 500
                w["frames"] = d.run.signal.compact(frames)
            with self.subTest(name=name), self.assertRaises(ValueError):
                d.wave(w, d.run.CASES[0], {}, d.ref.identities(w["saves"][0]))

    def test_zip_walkthrough(self):
        raw = portal.kit(self.doc)
        self.assertEqual(raw, portal.kit(self.doc))
        with (
            tempfile.TemporaryDirectory() as tmp,
            zipfile.ZipFile(io.BytesIO(raw)) as z,
        ):
            self.assertIsNone(z.testzip())
            self.assertEqual(len(z.namelist()), 7)
            z.extractall(tmp)
            root = Path(tmp)
            commands = []
            for block in (root / "START.ko.md").read_text().split("```sh\n")[1:]:
                commands += block.split("\n```", 1)[0].splitlines()
            self.assertEqual(len(commands), 4)
            output = []
            for cmd in commands:
                argv = shlex.split(cmd)
                self.assertEqual(argv[:4], ["python3", "-I", "-B", "-S"])
                self.assertEqual(argv[-2], "<")
                result = subprocess.run(
                    [sys.executable, *argv[1:-2]],
                    cwd=tmp,
                    input=(root / argv[-1]).read_bytes(),
                    capture_output=True,
                    check=True,
                    timeout=10,
                )
                self.assertEqual(result.stderr, b"")
                output.append(json.loads(result.stdout))
            self.assertEqual(output[0], output[1])
            self.assertEqual(
                output[0],
                {
                    "totals": [99000, 102000, 99000],
                    "current_only": False,
                    "with_history": True,
                    "newer": True,
                    "shown": False,
                    "ordered": False,
                },
            )
            self.assertEqual(
                output[2], json.loads((root / "device.json").read_bytes())[-1]
            )
            self.assertEqual(
                output[3], {"review_at": 11, "displayed": False, "orders": 0}
            )
