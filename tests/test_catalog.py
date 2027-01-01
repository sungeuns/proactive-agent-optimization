"""Exercise frozen merchant feeds through the offline importer and strict replay."""

import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from tools import catalog

ROOT = Path(__file__).resolve().parents[1]
START, END = "2030-01-01T00:00Z", "2030-01-01T01:00Z"


class CatalogTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name) / "secret-location"
        shutil.copytree(ROOT / "examples/catalog", self.folder)
        self.before = self.folder / "before.tsv"
        self.after = self.folder / "after.tsv"
        self.checkout = self.folder / "checkout.tsv"

    def rows(self, checks=(0, 600, 2400)):
        return json.loads(
            catalog.convert(self.folder, START, END, 700000, list(checks))
        )

    def invoke(self, ceiling="700000", extra=()):
        return subprocess.run(
            [
                sys.executable,
                "-B",
                "tools/catalog.py",
                str(self.folder),
                "--start",
                START,
                "--end",
                END,
                "--ceiling",
                ceiling,
                "--checks",
                "0",
                "600",
                "2400",
                *extra,
            ],
            cwd=ROOT,
            capture_output=True,
            check=False,
        )

    def strict(self, status):
        raw = self.invoke()
        self.assertEqual(raw.returncode, 0, raw.stderr)
        result = subprocess.run(
            ["node", "tools/replay.cjs", "--require-clean", "-"],
            cwd=ROOT,
            input=raw.stdout,
            capture_output=True,
            check=False,
        )
        self.assertEqual(result.returncode, status, result.stderr)
        return json.loads(result.stdout)

    def test_strict_gate_changes_with_publication(self):
        report = self.strict(0)
        self.assertEqual(
            (report["readsPerArm"], report["gained"], report["invalidFixed"]), (6, 1, 1)
        )
        self.assertEqual(report["details"][0]["after"]["delay"], 15)
        self.assertEqual(report["details"][1]["after"]["outcome"], "quiet")
        self.after.write_bytes(self.before.read_bytes())
        self.assertEqual(self.strict(1)["failures"], ["miss", "invalid"])

    def test_timezone_scheduled_transitions_and_expiry(self):
        row = self.rows((599, 600, 2399, 2400))[0]
        self.assertEqual(
            [(c["after"]["total"], c["after"]["valid_until"]) for c in row["checks"]],
            [(930000, 600), (700000, 2400), (700000, 2400), (930000, 3600)],
        )
        for checks in [[], [0, 0], [1, 0], [-1], [3600], list(range(65))]:
            with self.assertRaises(catalog.Invalid):
                self.rows(checks)

    def test_full_outer_join_and_unobserved_gaps(self):
        self.before.write_bytes(self.before.read_bytes().replace(b"Q1", b"Q3"))
        self.after.write_bytes(self.after.read_bytes().replace(b"Q2", b"Q4"))
        rows = self.rows()
        self.assertEqual([r["sku"] for r in rows], ["Q1", "Q2", "Q3", "Q4"])
        self.assertIsNone(rows[0]["checks"][0]["before"])
        self.assertIsNone(rows[1]["checks"][0]["after"])
        self.assertIsNone(rows[2]["windows"])
        self.assertIsNone(rows[3]["windows"])
        self.assertEqual(self.strict(1)["unknown"], 4)

    def test_repeated_options_never_replace_study_parameters(self):
        for extra in [
            ("--checks", "600"),
            ("--ceiling=710000",),
            ("--start", START),
            ("--end", END),
        ]:
            with self.subTest(extra=extra):
                self.check_rejected(self.invoke(extra=extra))

    def test_python_entry_point_requires_integer_amounts_and_offsets(self):
        for ceiling, checks in [
            (True, [0]),
            (700000.5, [0]),
            (700000, [False, 600]),
            (700000, [0, 600.0]),
        ]:
            with (
                self.subTest(ceiling=ceiling, checks=checks),
                self.assertRaises(catalog.Invalid),
            ):
                catalog.convert(self.folder, START, END, ceiling, checks)

    def test_known_stockout_and_unknown_ledger_are_distinct(self):
        original = self.checkout.read_bytes()
        first = original.splitlines()[1]
        self.checkout.write_bytes(original.replace(first + b"\n", b""))
        self.assertIsNone(self.rows()[0]["windows"])
        self.assertEqual(self.strict(1)["unknown"], 1)
        self.checkout.write_bytes(original.replace(b"700000 KRW", b"out_of_stock"))
        self.assertEqual(len(self.rows()[0]["windows"]), 2)
        self.assertEqual(self.strict(1)["after"]["invalid"], 1)
        self.checkout.write_bytes(original + first + b"\n")
        with self.assertRaises(catalog.Invalid):
            self.rows()

    def test_reject_ambiguous_or_mixed_scope(self):
        data = self.after.read_bytes()
        for old, new in [
            (b"availability", b"price"),
            (b"in_stock", b"preorder"),
            (b"Q1", b"Q2"),
            (b"Q1", b"q1"),
            (b"Q1", b"../Q1"),
            (b"KR:::", b"US:::"),
            (b"KR:::", b"KR::express:"),
            (b"KR:::30000 KRW", b""),
            (b"KR:::30000 KRW", b"KR:::3 USD"),
            (b"900000 KRW", b"900000 JPY"),
            (b"900000 KRW", b"9007199254740991 KRW"),
            (b"670000 KRW", b""),
            (b"670000 KRW", b"900000 KRW"),
            (b"09:10", b"09:40"),
            (b"+0900", b"+0960"),
            (b"+0900", b""),
            (b"01-01", b"02-30"),
        ]:
            with self.subTest(old=old, new=new), self.assertRaises(catalog.Invalid):
                self.after.write_bytes(data.replace(old, new, 1))
                self.rows()
        for text in ["0 KRW", "1.01 KRW", "1e3 KRW", "1,000 KRW", "-100 KRW", "1 KRW "]:
            with self.assertRaises(catalog.Invalid):
                catalog.amount(text)
        self.assertEqual(catalog.amount("75000.00 KRW"), 75000)

    def test_private_input_never_appears_in_diagnostics(self):
        original = self.after.read_bytes()
        for data in [
            original.replace(b"in_stock", b"secret-token"),
            b"\xff",
            b"x" * (1 << 20) + b"1",
        ]:
            self.after.write_bytes(data)
            self.check_rejected(self.invoke())
        self.after.unlink()
        self.check_rejected(self.invoke())
        self.check_rejected(self.invoke("secret-token"))

    def check_rejected(self, result):
        self.assertEqual((result.returncode, result.stdout), (2, b""))
        self.assertNotRegex(result.stderr, rb"secret|Traceback|Q1|900000")
