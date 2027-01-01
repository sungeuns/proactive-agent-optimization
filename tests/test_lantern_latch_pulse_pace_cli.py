import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from optional import lantern_latch_pulse_pace_kit as kit
from tools import lantern_latch_pulse_pace_cli as cli


def series(*prices):
    return [
        (
            "id,price,shipping,availability,observed_at,brand\n"
            f"PRIVATE,{amount} KRW,KR:::0 KRW,in_stock,2025-05-11T09:{i:02}:00Z,Shop\n"
        ).encode()
        for i, amount in enumerate(prices)
    ]


class PaceCliTest(unittest.TestCase):
    def bundled(self, folder, *args):
        return subprocess.run(
            [sys.executable, "-I", "-B", kit.NAME, *args],
            cwd=folder,
            check=False,
            text=True,
            capture_output=True,
            timeout=15,
        )

    def test_portable_examples_and_private_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            payload = kit.build()
            kit.verify(payload)
            archive = folder / kit.NAME
            archive.write_bytes(payload)
            with zipfile.ZipFile(archive) as z:
                self.assertEqual(len(z.namelist()), len(set(z.namelist())))
                self.assertIn("START.ko.md", z.namelist())
                for name in z.namelist():
                    if name.startswith("example/"):
                        z.extract(name, folder)
            samples = sorted((folder / "example").glob("*.csv"))
            budgets = folder / "example/budgets.json"
            demo = self.bundled(tmp, "demo")
            self.assertEqual(demo.returncode, 0, demo.stderr)
            compared = self.bundled(tmp, "compare", "--reads", "1", budgets, *samples)
            self.assertEqual(compared.stdout, demo.stdout)
            sizing = self.bundled(tmp, "cost-demo")
            self.assertEqual(sizing.returncode, 0, sizing.stderr)
            priced = self.bundled(tmp, "cost", budgets, *samples)
            self.assertEqual(priced.stdout, sizing.stdout)
            costs = json.loads(sizing.stdout)
            self.assertTrue(costs["synthetic_deadline_for_size_only"])
            self.assertFalse(costs["sent"] or costs["may_display"])
            self.assertEqual(
                costs["arms"]["direct"],
                {"frames": 4, "bytes": 104, "with64": 360, "found": 1},
            )
            self.assertEqual(costs["arms"]["full"], costs["arms"]["changed"])
            self.assertEqual(costs["arms"]["full"]["bytes"], 120)
            unordered = self.bundled(tmp, "cost", budgets, *reversed(samples))
            self.assertEqual(unordered.returncode, 2)
            self.assertEqual(unordered.stdout, "")
            result = json.loads(demo.stdout)
            self.assertFalse(result["sent"] or result["may_display"])
            self.assertEqual((result["episodes"], result["ended"]), (1, 1))
            for secret in ("BOOK", "TEA", "100000", "day1.csv", tmp):
                self.assertNotIn(secret, demo.stdout + compared.stderr)
                self.assertNotIn(
                    secret, priced.stdout + priced.stderr + unordered.stderr
                )
            for mode, visit, cost in zip(
                cli.MODES, (6, 2, 3, 4, 5), (0, 8, 16, 20, 40), strict=True
            ):
                arm = result["policies"][mode]
                self.assertEqual((arm["reads"], arm["hint_bytes"]), ([visit], cost))
                self.assertEqual(arm["caught"], int(mode == "range"))
                self.assertEqual(arm["missed_expired"], int(mode != "range"))
            private = folder / "PRIVATE.json"
            for raw in (b'{"BOOK":100000,"BOOK":100000}', b" " * (cli.CAP_BYTES + 1)):
                private.write_bytes(raw)
                failed = self.bundled(tmp, "compare", private, *samples)
                self.assertEqual(failed.returncode, 2)
                self.assertEqual(failed.stdout, "")
                self.assertNotIn("PRIVATE", failed.stderr)
                self.assertNotIn(tmp, failed.stderr)

    def test_cost_ignores_enrollment_and_counts_reentry(self):
        result = cli.cost(series(99, 99, 101, 100, 100, 110, 90), {"PRIVATE": 100})
        self.assertEqual(result["episodes"], 2)
        for mode, frames in (("full", 6), ("changed", 4), ("direct", 2)):
            row = result["arms"][mode]
            self.assertEqual((row["frames"], row["found"]), (frames, 2))
            self.assertEqual(row["with64"], row["bytes"] + 64 * frames)
        quiet = cli.cost(series(100, 100), {"PRIVATE": 100})
        for mode in ("changed", "direct"):
            self.assertEqual(quiet["arms"][mode]["bytes"], 0)

    def test_reentry_after_enrollment_and_delayed_confirmation(self):
        rows = series(90, 110, 100, 120, 99, 99)
        report = cli.compare(rows, {"PRIVATE": 100})
        self.assertEqual((report["episodes"], report["ended"]), (2, 1))
        timed = report["policies"]["clock"]
        self.assertEqual((timed["missed_expired"], timed["delay_ticks_sum"]), (1, 1))
        early = report["policies"]["range"]
        self.assertEqual((early["missed_open"], early["on_start"]), (1, 1))
        complete = cli.compare(rows, {"PRIVATE": 100}, 5)
        for arm in complete["policies"].values():
            self.assertEqual(arm["caught"], 2)
            self.assertEqual(arm["reads"], [2, 3, 4, 5, 6])

    def test_no_credit_after_eviction_and_forced_quiet_reads(self):
        report = cli.compare(series(110, 100, 99, 98, 97), {"PRIVATE": 100})
        timed = report["policies"]["clock"]
        self.assertEqual((timed["caught"], timed["unknown_queries"]), (0, 1))
        self.assertEqual(report["policies"]["range"]["caught"], 1)
        quiet = cli.compare(series(*([99] * 33)), {"PRIVATE": 100}, 2)
        self.assertEqual(quiet["policies"]["clock"]["reads"], [17, 33])
        self.assertEqual(quiet["policies"]["range"]["reads"], [32, 33])
        self.assertEqual(quiet["episodes"], 0)

    def test_input_boundaries(self):
        a, b = series(101, 100)
        for rows in (
            [a],
            [b, a],
            [a, a],
            [a, b.replace(b"Shop", b"Other")],
            [a, b.replace(b"PRIVATE", b"X")],
            [a, b.replace(b"KRW", b"USD")],
            series(*([1] * 34)),
        ):
            with self.assertRaises(ValueError):
                cli.compare(rows, {"PRIVATE": 100})
        for caps in ({}, {"X": 100}, {"PRIVATE": True}):
            with self.assertRaises(ValueError):
                cli.compare([a, b], caps)
        for reads in (0, 2, True):
            with self.assertRaises(ValueError):
                cli.compare([a, b], {"PRIVATE": 100}, reads)
        with (
            patch.object(cli, "MAX_BYTES", len(a) + len(b) - 1),
            self.assertRaises(ValueError),
        ):
            cli.compare([a, b], {"PRIVATE": 100})
