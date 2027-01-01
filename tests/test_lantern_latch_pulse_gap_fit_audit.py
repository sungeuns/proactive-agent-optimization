"""Package boundaries, counterfactual checks and the temporary host evidence."""

import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from copy import deepcopy
from pathlib import Path

from optional import lantern_latch_pulse_gap_fit as measured
from optional import lantern_latch_pulse_gap_fit_host as host
from optional import lantern_latch_pulse_gap_kit as kit
from optional import lantern_latch_pulse_gap_options as options


class FitAudit(unittest.TestCase):
    def test_paired_count_vs_operations_and_weak_outcomes(self):
        doc = measured.read()
        alt = options.read()
        for years, success in ((measured.ref.MAIN, 4839), (measured.ref.EXTRA, 856)):
            summary = measured.totals(doc, selected=years)
            self.assertEqual(summary["on_trial"]["pilot"], success)
            self.assertGreater(summary["on_trial"]["empty"], 0)
            self.assertGreater(summary["on_trial"]["timing"], 0)
            self.assertEqual(summary["csv_checks"], len(years) * 20)
            controls = summary["arms"]
            self.assertLess(
                controls["three"]["operations"], controls["selected"]["operations"]
            )
            self.assertLess(
                controls["quiet_alternative"]["operations"],
                controls["three"]["operations"],
            )
            for d in measured.DELAYS:
                row = measured.totals(doc, d, years)
                both = options.totals(alt, d, years)
                self.assertEqual(
                    both["option"]["counts"]["three"], row["training"]["empty"]
                )
                for typ in ("option", "unknown"):
                    a = both[typ]["metrics"]
                    self.assertEqual(
                        a["within3h"] + a["missed"] + a["late"], row["episodes"]
                    )
                    self.assertLessEqual(
                        a["both_fixed"], row["arms"]["m60"]["within3h"]
                    )
                    self.assertEqual(a["operations"], a["requests"] + a["sent"])

    def test_invalid_measured_overlaps_and_unsupported_launches(self):
        for module in (measured, options):
            doc = deepcopy(module.read())
            row = doc["panels"]["2019"]["0"]
            if module is measured:
                row["arms"]["m60"]["paired_hourly"] += 10000
            else:
                row["option"]["metrics"]["both_fixed"] += 10000
            with self.assertRaises(ValueError):
                module.check(doc)
        evidence = host.read()
        self.assertEqual(evidence["command_count"], 7)
        self.assertEqual(evidence["rows"][2]["reason"], "pilot")
        self.assertEqual(evidence["rows"][2]["observed"], "timing")
        self.assertEqual(evidence["rows"][-2]["code"], 2)
        for key in ("sent", "may_display"):
            with self.assertRaises(ValueError):
                host.check(evidence | {key: True})
        changed = deepcopy(evidence)
        changed["rows"][0]["budgets"] = {}
        with self.assertRaises(ValueError):
            host.check(changed)


class FitCLI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.blob = kit.build()

    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.cwd = Path(td.name)
        path = self.cwd / kit.NAME
        path.write_bytes(self.blob)
        with zipfile.ZipFile(path) as z:
            for n in z.namelist():
                if n.startswith("trial/"):
                    z.extract(n, self.cwd)
        self.files = (
            "fit",
            "20",
            "trial/opening.csv",
            "trial/changes.csv",
            "trial/closing.csv",
            "trial/budgets.json",
        )

    def cli(self, *args, code=0):
        run = subprocess.run(
            [sys.executable, "-I", "-B", "-S", kit.NAME, *args],
            capture_output=True,
            cwd=self.cwd,
            check=False,
            timeout=15,
        )
        self.assertEqual(run.returncode, code, run.stderr[:180])
        if code:
            self.assertFalse(run.stdout)
            self.assertNotIn(b"BOOK", run.stderr)
        else:
            self.assertFalse(run.stderr)
        return run.stdout

    def test_local_example_reports_reproduce_without_item_values(self):
        raw = self.cli("fit-demo")
        self.assertEqual(self.cli(*self.files), raw)
        doc = json.loads(raw)
        self.assertEqual(doc["reason"], "timing")
        self.assertEqual(doc["option"], "m0")
        result = doc["evaluation"]["arms"]
        self.assertEqual(result["m0"]["within3h"], 5)
        self.assertEqual(result["m60"]["paired_hourly"], 2)
        report = self.cli("fit-demo", "--html")
        self.assertEqual(
            report, (kit.ROOT / "docs/lantern-latch-pulse-gap-fit.ko.html").read_bytes()
        )
        own = self.cli(*self.files, "--limit", "28", "--delay", "600", "--html")
        self.assertIn("상한 28회".encode(), own)
        self.assertIn("지연 600초".encode(), own)
        self.assertNotIn("예시 기록".encode(), own)
        for forbidden in (
            b"BOOK",
            b"BAG",
            b"100000",
            b"2025-01",
            b"98000",
            b"trial/",
            b"KRW",
            b"<script",
            b"javascript:",
        ):
            self.assertNotIn(forbidden, report + own + raw)
        reply = json.loads(self.cli(*self.files, "--brief"))
        self.assertEqual(
            reply,
            {
                "status": "fit",
                "reason": "timing",
                "observed_reason": "timing",
                "scheduled": False,
                "may_display": False,
                "sent": False,
            },
        )

    def test_no_evidence_and_inconsistent_inputs_cannot_emit_a_misleading_report(self):
        (self.cwd / self.files[-1]).write_bytes(b'{"BOOK":10}')
        result = json.loads(self.cli(*self.files, "--brief"))
        self.assertEqual(
            (result["reason"], result["observed_reason"]), ("empty", "empty")
        )
        self.assertIn("비교 보류".encode(), self.cli(*self.files, "--html"))
        for key, value in (
            ("--limit", "01"),
            ("--limit", "57"),
            ("--limit", "13"),
            ("--delay", "86401"),
            ("--delay", "-1"),
        ):
            self.cli(*self.files, key, value, "--html", code=2)
        self.cli("fit-demo", "--brief", "--html", code=2)
        self.cli("fit", "19", *self.files[2:], "--html", code=2)
        (self.cwd / self.files[-1]).write_bytes(b'{"BOOK":100000,"BOOK":50000}')
        self.cli(*self.files, "--brief", code=2)
