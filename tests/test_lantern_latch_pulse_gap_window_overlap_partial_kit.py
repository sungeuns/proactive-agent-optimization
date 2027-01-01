"""Verify the offline partial-catalog archive and the commands in its Korean guide."""

import csv
import io
import json
import re
import subprocess
import sys
import tempfile
import unittest
import zipfile
from datetime import datetime
from pathlib import Path

from optional import lantern_latch_pulse_gap_window_overlap_partial_kit as kit


class PartialKit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = kit.build()

    def test_reproducible_archive_and_restarted_cli(self):
        kit.verify(self.raw)
        with zipfile.ZipFile(io.BytesIO(self.raw)) as z:
            expected = {
                "START.ko.md",
                "demo.py",
                "partial.py",
                "wait.py",
                "batch.py",
                "watch.py",
                "merchant.py",
                "private/watches.json",
                *(f"seller/{i}.csv" for i in range(7)),
                *(f"public/{i}.json" for i in range(1, 7)),
            }
            self.assertEqual(z.namelist(), sorted(expected))
            self.assertTrue(
                all(f.external_attr >> 16 == 0o100600 for f in z.infolist())
            )
            self.assertEqual(json.loads(z.read("private/watches.json")), kit.WATCHES)

    def test_one_omitted_row_affects_exactly_two_public_files(self):
        with zipfile.ZipFile(io.BytesIO(self.raw)) as z:
            previous = {}
            for i in range(7):
                at = 1700000100 + i * 100
                rows = csv.DictReader(io.StringIO(z.read(f"seller/{i}.csv").decode()))
                prices = {}
                for row in rows:
                    stamp = datetime.fromisoformat(row["observed_at"])
                    self.assertEqual(stamp.timestamp(), at)
                    self.assertEqual(row["shipping"], "KR:::3000 KRW")
                    prices[row["id"]] = int(row["price"].split()[0]) + 3000
                self.assertEqual(set(prices), {"BOOK"} if i == 2 else {"BOOK", "PEN"})
                if i:
                    # Only a falling total requires both observations in Trail.
                    visible = []
                    for sku in sorted(previous.keys() & prices.keys()):
                        points = [[1, prices[sku]]]
                        if previous[sku] > prices[sku]:
                            points.insert(0, [0, previous[sku]])
                        visible.append([sku, points])
                    self.assertEqual(
                        json.loads(z.read(f"public/{i}.json")),
                        ["OfferWatch-Trail-1", "Trial", [at - 100, at], visible],
                    )
                previous = prices

    def test_documented_commands_match_demo_and_waitlist(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            zipfile.ZipFile(io.BytesIO(self.raw)) as z,
        ):
            z.extractall(tmp)
            guide = z.read("START.ko.md").decode("utf-8")
            demo, steps, waitlist = re.findall(r"```sh\n(.*?)\n```", guide, re.DOTALL)
            expected = json.loads(
                re.search(r"```json\n(.*?)\n```", guide, re.DOTALL)[1]
            )

            def run(line):
                command, _, source = line.partition(" < ")
                args = command.split()
                self.assertEqual(args[:4], ["python3", "-I", "-B", "-S"])
                self.assertIn(args[4], {"demo.py", "partial.py", "wait.py"})
                result = subprocess.run(
                    [sys.executable, *args[1:]],
                    cwd=tmp,
                    input=z.read(source) if source else b"",
                    capture_output=True,
                    check=True,
                    timeout=10,
                )
                self.assertEqual(result.stderr, b"")
                return json.loads(result.stdout)

            self.assertEqual(run(demo), expected)
            self.assertFalse((Path(tmp) / "private/demo.db").exists())
            answers = [run(line) for line in steps.splitlines()]
            self.assertEqual(len(answers), 14)
            self.assertEqual(answers[0]["gone"]["status"], "started")
            reviews = []
            for result in answers[1:]:
                self.assertEqual(result["gone"]["status"], "withdrawn")
                for key, row in result.items():
                    for flag in ("sent", "scheduled", "may_display"):
                        self.assertIs(row[flag], False)
                    if row["status"] == "review":
                        reviews.append([key, row["observed"]])
            self.assertEqual(reviews, expected["reviews"])
            self.assertEqual(
                [r["pen"]["status"] for r in answers[2::2]],
                ["missing", "missing", "resumed", "advanced", "advanced", "replay"],
            )
            for key in ("book", "pen"):
                self.assertEqual(answers[-1][key]["status"], "empty")

            waiting = [run(line) for line in waitlist.splitlines()]
            self.assertEqual(len(waiting), 8)
            self.assertTrue((Path(tmp) / "private/wait.db").is_file())
            self.assertEqual(waiting[0]["book"]["status"], "started")
            self.assertEqual(waiting[0]["gone"], waiting[0]["pen"])
            visits = [waiting[0], *waiting[2:6]]
            self.assertEqual(
                [reply["pen"]["status"] for reply in visits],
                ["waiting", "waiting", "started", "advanced", "advanced"],
            )
            for index, reply in enumerate(visits, 2):
                self.assertEqual(reply["pen"]["through"], 1700000100 + 100 * index)
                self.assertIs(reply["pen"]["pending"], index == 6)
            for reply in waiting[1:]:
                self.assertEqual(reply["gone"]["status"], "withdrawn")
            for reply in waiting:
                for item in reply.values():
                    for flag in ("sent", "scheduled", "may_display"):
                        self.assertIs(item[flag], False)
            self.assertEqual(
                [
                    (key, row["over_at"], row["observed"], row["total"])
                    for reply in waiting
                    for key, row in reply.items()
                    if row["status"] == "review"
                ],
                [("pen", 1700000600, 1700000700, 99000)],
            )
            for key in ("book", "pen"):
                self.assertEqual(waiting[-1][key]["status"], "empty")

    def test_regular_init_still_rejects_an_absent_sku(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            zipfile.ZipFile(io.BytesIO(self.raw)) as z,
        ):
            z.extractall(tmp)
            result = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    "-S",
                    "partial.py",
                    "init",
                    "private/demo.db",
                    "private/watches.json",
                    "1700000300",
                    "1700000300",
                ],
                cwd=tmp,
                input=z.read("public/2.json"),
                capture_output=True,
                check=False,
                timeout=10,
            )
            self.assertEqual(
                (result.returncode, result.stdout, result.stderr), (2, b"", b"hold\n")
            )
            self.assertFalse((Path(tmp) / "private/demo.db").exists())
