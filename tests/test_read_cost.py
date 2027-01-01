import json
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.read_cost import HEADER, MAX_BYTES, MAX_ROWS, Invalid, analyze

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "examples/scope/read-counts.csv"


def histogram(*rows):
    return b"\n".join((HEADER, *rows)) + b"\n"


def cli(*args):
    return subprocess.run(
        [sys.executable, "-B", "-m", "tools.read_cost", *args],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
    )


class ReadCostTests(unittest.TestCase):
    def test_example_matches_study(self):
        result = analyze(SAMPLE.read_bytes())
        self.assertEqual(result["extra_refreshes"], 1)
        for name, public in (("baseline", 32), ("shared", 2), ("refreshed", 3)):
            row = result[name]
            self.assertEqual(row["public_reads"], public)
            self.assertEqual(row["private_reads"], 15)
            self.assertEqual(row["total_reads"], public + 15)
            if name != "baseline":
                self.assertEqual(row["saved_reads"], 32 - public)
                self.assertEqual(row["public_factor"], 32 / public)
                self.assertEqual(row["total_factor"], 47 / (public + 15))

    def test_distinct_groups_and_singletons(self):
        first, second = b"1,4,2,0", b"4,2,6,1"
        report = analyze(histogram(first, second))
        reverse = histogram(second, first).rstrip(b"\n").replace(b"\n", b"\r\n")
        self.assertEqual(analyze(b"\xef\xbb\xbf" + reverse), report)
        self.assertEqual(report["baseline"]["total_reads"], 20)
        self.assertEqual(report["shared"]["total_reads"], 14)
        self.assertEqual(report["refreshed"]["total_reads"], 15)
        self.assertEqual(report["refreshed"]["saved_reads"], 5)
        self.assertEqual(report["refreshed"]["total_factor"], 20 / 15)

    def test_savings_can_be_zero_or_negative(self):
        singletons = analyze(histogram(b"1,15,0,0"))
        self.assertEqual(singletons["shared"], singletons["refreshed"])
        self.assertEqual(singletons["shared"]["saved_reads"], 0)
        for extras in range(5):
            report = analyze(histogram(f"3,1,2,{extras}".encode()))
            self.assertEqual(report["refreshed"]["saved_reads"], 2 - extras)
            self.assertEqual(report["refreshed"]["total_factor"], 5 / (3 + extras))

    def test_strict_header_buckets_and_counts(self):
        row = b"16,2,15,1"
        for raw in (
            b"",
            HEADER,
            row,
            b"groups,readers,private_reads,extra_refreshes\n" + row,
            HEADER + b",extra_refreshes\n16,2,15,1,1",
            histogram(row, HEADER),
            histogram(row, row),
            histogram(row, b"16,3,0,0"),
            histogram(b"1,2,3"),
            histogram(b"1,2,3,4,5"),
            histogram(b"1,2,,4"),
            histogram(row, b""),
            histogram(b"0,1,2,3"),
            histogram(b"1,0,2,3"),
            histogram(b"01,1,2,3"),
            histogram(b"1,1,-1,3"),
            histogram(b"1, 1,2,3"),
            histogram(b"1,1,0,1.5"),
            histogram(b"1,1,2,=3"),
            histogram(b'1,"1",2,3'),
            histogram(b"1,1,2,\xff"),
            histogram("1,1,2,３".encode()),
            HEADER + b"\n1,1,2,3\r",
        ):
            with self.subTest(raw=raw), self.assertRaises(Invalid):
                analyze(raw)

    def test_bounds(self):
        row = [b"1000000"] * 4
        self.assertEqual(
            analyze(histogram(b",".join(row)))["baseline"]["public_reads"], 10**12
        )
        for index in range(4):
            bad = row.copy()
            bad[index] = b"1000001"
            with self.assertRaises(Invalid):
                analyze(histogram(b",".join(bad)))
        rows = [f"{i + 1},1,0,0".encode() for i in range(MAX_ROWS)]
        self.assertEqual(analyze(histogram(*rows))["shared"]["total_reads"], MAX_ROWS)
        with self.assertRaises(Invalid):
            analyze(histogram(*rows, b"1000000,1,0,0"))
        with self.assertRaisesRegex(Invalid, "KiB"):
            analyze(b"x" * (MAX_BYTES + 1))

    def test_cli_output_and_diagnostics(self):
        process = cli(SAMPLE)
        self.assertEqual(process.returncode, 0)
        self.assertFalse(process.stderr)
        self.assertEqual(json.loads(process.stdout), analyze(SAMPLE.read_bytes()))
        with TemporaryDirectory() as folder:
            path = Path(folder) / "sensitive-name.csv"
            for raw in (
                None,
                histogram(b"sensitive-content,1,2,3"),
                b"x" * (MAX_BYTES + 1),
            ):
                if raw is not None:
                    path.write_bytes(raw)
                process = cli(path)
                self.assertEqual(process.returncode, 2)
                self.assertFalse(process.stdout)
                self.assertTrue(process.stderr)
                self.assertNotIn("sensitive", process.stderr)
                self.assertNotIn("Traceback", process.stderr)
            self.assertNotIn("sensitive", cli(path, "sensitive-argument").stderr)
