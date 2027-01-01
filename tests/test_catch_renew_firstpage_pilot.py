"""Merchant-owned timestamp replay and isolated kit smoke tests."""

import json
import random
import shutil
import subprocess
import sys
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from optional import catch_renew_firstpage_burst as historical
from tools import offerwatch_renew_firstpage as burst

EXAMPLE = Path(__file__).resolve().parents[1] / "examples/firstpage.csv"


class LocalPilot(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root / "firstpage.csv"

    def cli(self, *args):
        return subprocess.run(
            [sys.executable, "-I", "Burst.py", *args],
            cwd=self.root,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )

    def test_standalone_and_synthetic_input(self):
        shutil.copyfile(burst.__file__, self.root / "Burst.py")
        demo = self.cli("demo")
        self.assertEqual(demo.returncode, 0, demo.stderr)
        self.assertEqual(self.cli().stdout, demo.stdout)
        shutil.copyfile(EXAMPLE, self.path)
        file = self.cli("firstpage.csv")
        self.assertEqual(file.returncode, 0, file.stderr)
        self.assertEqual(file.stdout, demo.stdout)
        self.assertEqual(len(list(self.root.iterdir())), 2)
        result = json.loads(file.stdout)
        self.assertEqual(
            (result["drops"], result["peakPerPeriod"], result["periodsOverPage"]),
            (62, 41, 2),
        )
        for name, calls, p99 in [
            ("one", 6, 460),
            ("drain", 9, 160),
            ("budget", 9, 160),
        ]:
            row = result["runs"][name]
            self.assertEqual(
                (row["calls"], row["p99"], row["incomplete"]), (calls, p99, 0)
            )

    def test_bounded_reads_same_cost(self):
        r = burst.run(["demo", "--roundtrip", "75", "--per-1000", "0.000001"])
        self.assertEqual(r["budgetPages"], 2)
        for name, skip, delay in [("drain", 1, 435), ("budget", 0, 305)]:
            row = r["runs"][name]
            self.assertEqual((row["skippedTicks"], row["p99"]), (skip, delay))
            self.assertEqual(row["calls"], 8)
            self.assertEqual(Decimal(row["cost"]), Decimal("0.000000008"))

    def test_crlf_atomic_tick_and_millisecond_precision(self):
        self.path.write_bytes(b"second\r\n0\r\n0\r\n9\r\n10")
        r = burst.run(
            [
                str(self.path),
                "--until",
                "20",
                "--period",
                "10",
                "--page",
                "2",
                "--roundtrip",
                "0.005",
                "--check",
                "0.007",
            ]
        )
        self.assertEqual((r["drops"], r["peakPerPeriod"]), (4, 3))
        row = r["runs"]["drain"]
        self.assertEqual(
            (row["calls"], row["p99"], row["completesLater"]), (3, 10.012, 1)
        )
        self.assertEqual(r["runs"]["one"]["completesLater"], 2)

    def test_unread_tail_not_counted_as_zero_delay(self):
        self.path.write_bytes(b"second\n0\n0\n0\n20\n")
        r = burst.run(
            [str(self.path), "--until", "21", "--period", "10", "--page", "1"]
        )
        row = r["runs"]["one"]
        # First display completes exactly on the second tick, inside the window.
        self.assertEqual(
            (row["unread"], row["completesLater"], row["incomplete"]), (2, 1, 3)
        )
        self.assertIsNone(row["p99"])
        self.assertIsNone(row["max"])
        self.assertEqual(r["runs"]["drain"]["unread"], 1)
        self.assertEqual(r["runs"]["budget"]["unread"], 1)

    def test_long_quiet_period(self):
        self.path.write_bytes(b"second\n31622399\n")
        r = burst.run(
            [
                str(self.path),
                "--until",
                "31622400",
                "--period",
                "1",
                "--roundtrip",
                "0.001",
                "--check",
                "0",
            ]
        )
        self.assertEqual(r["runs"]["one"]["emptyCalls"], 31622399)
        self.assertEqual(r["runs"]["budget"]["p99"], 1.001)
        self.assertEqual(r["runs"]["drain"]["incomplete"], 1)

    def test_percentile_excludes_top_one_percent(self):
        self.path.write_bytes(b"second\n0\n" + b"9\n" * 99)
        row = burst.run([str(self.path), "--page", "100", "--period", "10"])["runs"][
            "drain"
        ]
        self.assertEqual((row["p99"], row["max"]), (11, 20))

    def test_bad_file_does_not_leak_contents_or_names(self):
        shutil.copyfile(burst.__file__, self.root / "Burst.py")
        self.path.write_bytes(b"second\nprivate-private\n")
        for name in ("firstpage.csv", "private-not-present.csv", "--private-option"):
            with self.subTest(name=name):
                result = self.cli(name)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, "")
                self.assertNotIn("private", result.stderr)
                self.assertNotIn("Traceback", result.stderr)

    def test_strict_single_sorted_column(self):
        corrupt = [
            b"",
            b"second",
            b"second,sku\n1,A",
            b"second\n0\n1\n\n",
            b"second\n2\n1",
        ]
        corrupt.extend(
            b"second\n" + v + b"\n"
            for v in (
                b"-1",
                b"+1",
                b"1 ",
                b"01",
                b"2.0",
                b"1\r2",
                b"1,2",
                b"1\x00",
                b"\xff",
                b"900",
                b"second",
                b'"1"',
            )
        )
        for raw in corrupt:
            with self.subTest(raw=raw):
                self.path.write_bytes(raw)
                with self.assertRaises(ValueError):
                    burst.run([str(self.path)])

    def test_bound_rows_and_bytes(self):
        self.path.write_bytes(b"second\n" + b"0\n" * (burst.MAX_ROWS + 1))
        with self.assertRaises(ValueError):
            burst.run([str(self.path)])
        with self.path.open("wb") as f:
            f.truncate(burst.MAX_BYTES + 1)
        with self.assertRaises(ValueError):
            burst.run([str(self.path)])
        with self.assertRaises(ValueError):
            burst.run([str(self.root)])

    def test_bound_options(self):
        for args in [
            "--roundtrip 0",
            "--roundtrip 151",
            "--roundtrip 0.0001",
            "--check NaN",
            "--check 86401",
            "--until 31622401",
            "--until 170",
            "--until -1",
            "--period 901",
            "--period 0",
            "--page 1e2",
            "--page 10001",
            "--page 10 --page 1",
            "--per-1000 1.0000001",
            "--per-1000 -1",
            "--per-1000 1000000000",
            "--per-1000 Infinity",
            "--pe 2",
        ]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                burst.run(args.split())

    def test_empty_tick_optimization_matches_independent_research_replay(self):
        rng = random.Random(353)
        for _ in range(200):
            step = rng.randint(1, 60)
            lag = rng.randint(1, step)
            until = rng.randint(step, step * 100)
            size = rng.randrange(1, 16)
            times = sorted(rng.randrange(until) for _ in range(rng.randint(1, 140)))
            for mode in ("one", "drain", "budget"):
                actual = burst.simulate(
                    times, step, size, lag * 1000, lag * 1000, until, Decimal(0), mode
                )
                ages, reference = historical.replay(
                    times, step, lag, size, mode, end=until
                )
                for a, b in (
                    ("calls", "calls"),
                    ("extraPages", "extraPages"),
                    ("skippedTicks", "skips"),
                    ("emptyCalls", "idle"),
                    ("peakPending", "peakPending"),
                    ("unread", "unserved"),
                ):
                    self.assertEqual(actual[a], reference[b])
                self.assertEqual(
                    actual["p99"], None if actual["unread"] else reference["p99"]
                )
                expected_late = sum(
                    t + age > until for t, age in zip(times, ages, strict=True)
                )
                self.assertEqual(actual["completesLater"], expected_late)
                self.assertEqual(actual["incomplete"], expected_late + actual["unread"])


if __name__ == "__main__":
    unittest.main()
