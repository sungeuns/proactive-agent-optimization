"""Portable spare-check kit, fixed inputs and opt-in-only replay without delivery."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from optional import lantern_latch_pulse_spare_kit as kit
from tools import lantern_latch_pulse_spare_cli as cli


class SpareKit(unittest.TestCase):
    def setUp(self):
        self.raws = list(cli.examples())
        self.fixture = cli.spare.train([cli.catalogs(self.raws)])

    def invoke(self, folder, *args, extracted=False, ok=True):
        report = subprocess.run(
            [sys.executable, "-I", "-B", "-S", "." if extracted else kit.NAME, *args],
            cwd=folder,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if ok:
            self.assertEqual(report.returncode, 0, report.stderr[:300])
            self.assertFalse(report.stderr)
        else:
            self.assertEqual(report.returncode, 2)
            self.assertFalse(report.stdout)
        for secret in ("ITEM01", "CONFIDENTIAL", str(folder), "2025-01-", "Traceback"):
            self.assertNotIn(secret, report.stdout + report.stderr)
        return report.stdout

    def test_frozen_release_reproduces_and_runs_without_repository(self):
        from optional import lantern_latch_pulse_spare_field as field

        model = field.read()["model"]
        with patch.object(kit, "FILE", kit.ROOT / "no-output-during-build.pyz"):
            payload = kit.build()
            self.assertFalse(kit.FILE.exists())
        self.assertEqual(payload, kit.build(model=model))
        kit.verify(payload)
        with self.assertRaises(ValueError):
            kit.verify(payload + b"?")
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / kit.NAME).write_bytes(payload)
            with zipfile.ZipFile(io.BytesIO(payload)) as z:
                self.assertIsNone(z.testzip())
                self.assertEqual(z.namelist(), sorted(set(z.namelist())))
                for name in z.namelist():
                    self.assertFalse(
                        Path(name).is_absolute() or ".." in Path(name).parts
                    )
                    self.assertNotIn("optional/", name)
                self.assertEqual(json.loads(z.read("tools/" + cli.MODEL)), model)
                self.assertIn("CC BY 4.0", z.read("START.ko.md").decode())
                self.assertEqual(
                    len([k for k in z.namelist() if k.startswith("example/")]), 25
                )
                # Run the archive before any of its modules or inputs are unpacked.
                default = self.invoke(folder, "demo")
                self.assertEqual(json.loads(default), cli.demo())
                self.assertEqual(list(folder.iterdir()), [folder / kit.NAME])
                z.extractall(folder)
            paths = sorted((folder / "example").glob("day*.csv"))
            args = ("--budget", "4", "--blocked", "8,12")
            trial = self.invoke(folder, "demo", *args)
            self.assertEqual(json.loads(trial), cli.demo(4, (8, 12)))
            self.assertEqual(self.invoke(folder, "compare", *args, *paths), trial)
            self.assertEqual(
                self.invoke(folder, "compare", *args, *paths, extracted=True), trial
            )
            self.assertIn("동의", self.invoke(folder, "compare", "--help"))

    def test_fixture_budget_masks_cost_attempts_even_when_all_blocked(self):
        for budget in cli.BUDGETS:
            results = cli.demo(budget, cli.spare.OPTIONAL, self.fixture)
            self.assertEqual(results["episodes"], 20)
            self.assertEqual(results["oracle_found"], 5)
            self.assertEqual(results["primary_found"], 5)
            self.assertEqual(results["primary"], [7, 17, 18, 22, 25])
            self.assertFalse(results["sent"] or results["may_display"])
            self.assertTrue(results["opt_in_required"])
            self.assertEqual(results["arms"]["spread"]["attempts"], budget)
            for row in results["arms"].values():
                self.assertEqual(row["found"], 5)
                self.assertEqual(row["missed"], 15)
                self.assertEqual(row["attempts"], row["failures"])
                self.assertLessEqual(row["attempts"], budget)

    def test_demo_distinguishes_bells_crossings_and_retries(self):
        clean = cli.demo(model=self.fixture)
        self.assertEqual(clean["oracle_found"], 14)
        self.assertEqual(clean["arms"]["spread"]["found"], 13)
        self.assertEqual(clean["arms"]["bell"]["trials"], [6, 8, 9, 10])
        self.assertEqual(clean["arms"]["first"]["trials"], [6, 8, 10, 11])
        lost = cli.demo(blocked=(12, 8), model=self.fixture)
        self.assertEqual(lost["blocked"], [8, 12])
        self.assertEqual(lost["oracle_found"], 13)
        self.assertEqual(lost["arms"]["retry"]["trials"], [6, 8, 9, 10])
        self.assertEqual(lost["arms"]["spread"]["failures"], 2)

    def test_rows_may_reorder_and_mix_tsv_and_csv(self):
        rows, caps = cli.catalogs(self.raws)
        self.assertEqual((len(rows), len(caps)), (25, 10))
        self.assertEqual((rows[0][0], caps[0]), (101000, 95950))
        first = self.raws[0].replace(b"98000 KRW", b"98001 KRW")
        self.assertEqual(cli.catalogs([first, *self.raws[1:]])[1][0], 95950)
        records = self.raws[7].splitlines()
        self.raws[7] = b"\n".join([records[0], *reversed(records[1:])]).replace(
            b",", b"\t"
        )
        self.assertEqual(cli.catalogs(self.raws), (rows, caps))

    def test_reject_incomplete_changed_and_out_of_order_catalogs(self):
        first = self.raws[0]
        change = first.replace(b"ITEM01", b"OTHER")
        branded = b"\n".join(
            line + (b",brand" if i == 0 else b",Other")
            for i, line in enumerate(first.splitlines())
        )
        zero = first.replace(b"98000 KRW,KR:::3000 KRW", b"1 KRW,KR:::0 KRW")
        for invalid in (
            *(
                [v, *self.raws[1:]]
                for v in (
                    change,
                    branded,
                    zero,
                    self.raws[1],
                    first.replace(b"KRW", b"USD"),
                    b"\n".join(first.splitlines()[:-1]),
                    first + first.splitlines()[-1].replace(b"ITEM10", b"ITEM11"),
                )
            ),
            self.raws[:-1],
            self.raws + [first],
            list(reversed(self.raws)),
        ):
            with self.assertRaises(ValueError):
                cli.catalogs(invalid)
        with (
            patch.object(cli, "MAX_BYTES", sum(map(len, self.raws)) - 1),
            self.assertRaises(ValueError),
        ):
            cli.catalogs(self.raws)

    def test_bad_options_do_not_echo_private_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / kit.NAME).write_bytes(kit.build(self.fixture))
            for args in (
                ("demo", "--budget", "3"),
                ("demo", "--budget", "0"),
                ("demo", "--blocked", "8,8"),
                ("demo", "--blocked", "6,7"),
                ("demo", "--blocked", "25"),
                ("demo", "--blocked", "8,"),
                ("demo", "--blocked", "CONFIDENTIAL"),
                ("compare", *(["CONFIDENTIAL.csv"] * 25)),
                ("compare", *(["CONFIDENTIAL.csv"] * 24)),
            ):
                self.invoke(folder, *args, ok=False)
        for budget in (True, 0, 3, 5, "1"):
            with self.assertRaises(ValueError):
                cli.demo(budget, model=self.fixture)
        for blocked in ((True,), (-1,), (5,), (17,), (8, 8), ("9",)):
            with self.assertRaises(ValueError):
                cli.demo(blocked=blocked, model=self.fixture)
