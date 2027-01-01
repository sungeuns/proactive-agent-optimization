"""Check the downloadable Sift example against measured rechecks and pixels."""

import json
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import TestCase
from zipfile import ZIP_STORED, ZipFile

from optional import catch_renew_sift as lab
from optional import catch_renew_sift_kit as kit
from tools import offerwatch_renew_sift_demo as demo


class SiftKit(TestCase):
    def test_regular_download_matches_audited_sources(self):
        self.assertEqual(kit.OUT.read_bytes(), kit.bundle())
        with ZipFile(kit.OUT) as package:
            self.assertIsNone(package.testzip())
            self.assertTrue(
                all(m.compress_type == ZIP_STORED for m in package.infolist())
            )
            self.assertEqual(
                json.loads(package.read("tools/samples.json")), kit.samples()
            )

    def test_self_contained_machine_output(self):
        with tempfile.TemporaryDirectory() as name:
            path = Path(name) / kit.OUT.name
            path.write_bytes(kit.OUT.read_bytes())
            cmd = [sys.executable, "-I", "-B", "-S", path.name, "demo"]
            for extra in ([], ["both"]):
                response = subprocess.run(
                    cmd + extra, cwd=name, capture_output=True, check=True, timeout=15
                )
                self.assertEqual(response.stderr, b"")
                data = json.loads(response.stdout)
                self.assertTrue(data["offline"])
                self.assertEqual(list(data["cases"]), extra or list(demo.CASES))
                methods = data["cases"]["both"]["strategies"]
                self.assertEqual(
                    [m["event_id"] for m in methods.values()], [None, 1, 2, 3, 3]
                )
                self.assertEqual(
                    methods["any"]["rechecks"][0]["reason"], "target_absent"
                )
                self.assertEqual(methods["id"]["rechecks"][0]["reason"], "over_budget")
                self.assertTrue(methods["json"]["shown"])
            self.assertEqual(list(Path(name).iterdir()), [path])

    def test_observations_match_full_report(self):
        cases = demo.replay(kit.samples())["cases"]
        runs = json.loads(lab.OUT.read_bytes())["runs"]
        for name, case in cases.items():
            observations = next(
                row["lanes"]
                for group in ("first", "silent")
                for row in runs[group]
                if row["case"] == name
            )
            for kind, method in case["strategies"].items():
                observed = observations[kind]
                self.assertEqual(method["screen_ms"], observed["screen_ms"])
                self.assertEqual(method["shown"], observed["shown"])
                self.assertEqual(method["event_id"], observed["trigger"])
                self.assertEqual(
                    [r["received_ms"] for r in method["rechecks"]],
                    observed["recheck_ms"],
                )
        cancel = cases["cancel"]
        latest = cancel["strategies"]["json"]
        self.assertEqual(latest["event_id"], 1)
        self.assertGreater(latest["rechecks"][0]["received_ms"], cancel["cancelled_ms"])
        self.assertFalse(latest["rechecks"][0]["confirmed"])
        self.assertFalse(latest["shown"])
        restock = cases["restock"]["strategies"]
        self.assertEqual(restock["html"]["rechecks"][0]["reason"], "too_late")
        self.assertTrue(restock["json"]["shown"])

    def test_missing_signal_is_not_a_new_first_signal(self):
        samples = kit.samples()
        samples["both"]["logs"]["json"]["events"].pop(0)
        with self.assertRaises(ValueError):
            demo.replay(samples, "both")

    def test_confirmation_does_not_prove_display(self):
        samples = kit.samples()
        samples["both"]["logs"]["html"]["screen_ms"] = []
        result = demo.replay(samples, "both")["cases"]["both"]["strategies"]["html"]
        self.assertTrue(result["rechecks"][0]["confirmed"])
        self.assertIsNotNone(result["submitted_ms"])
        self.assertFalse(result["shown"])
