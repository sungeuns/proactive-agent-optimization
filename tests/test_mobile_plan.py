"""Agent planner, fixed mobile practice fixture and archive boundaries."""

import io
import json
import shutil
import subprocess
import sys
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory

from pilot.offerwatch.scripts.watch import plan
from tools import skill_kit

ROOT = skill_kit.ROOT


class Plan(unittest.TestCase):
    def test_equivalent_to_last_moved_only(self):
        rows = json.loads((ROOT / "results/mobile-timing-hour.json").read_bytes())
        for name, data in rows.items():
            horizon = 604800 if name == "fuel" else 86400
            for record in data.values():
                first, last = record["fixed"]["start"]
                self.assertEqual(
                    plan(horizon, 300, 15, first)["offsets_seconds"], [first, last]
                )
                next_pair = plan(horizon, 3600, 15, first)
                self.assertEqual(
                    next_pair["offsets_seconds"], record["move_last"]["start"]
                )
                self.assertTrue(next_pair["kept_first"])
                self.assertEqual(record["move_last"]["lost"], 0)

    def test_earliest_and_latest_valid_check(self):
        for window in (1, 30, 100, 1500, 3600, 86400, 604800, 30 * 86400):
            for lead in (0, 1, 300, 600, 3600, window - 1, window):
                for latency in (1, 5, 15, 70, 1200):
                    for first in (0, window // 2, window - 1):
                        out = plan(window, lead, latency, first)
                        times = out["offsets_seconds"]
                        self.assertEqual(
                            out["status"], "planned" if times else "too_short"
                        )
                        self.assertFalse(out["armed"])
                        self.assertEqual(out["sent"], 0)
                        self.assertLessEqual(len(times), 2)
                        self.assertEqual(sorted(set(times)), times)
                        if times:
                            self.assertEqual(window - times[-1] - latency, max(1, lead))
                            self.assertEqual(times[0] >= 0, True)
                            if len(times) > 1:
                                self.assertEqual(times[0], first)
                                self.assertLessEqual(first + latency, times[1])
                        else:
                            self.assertGreater(max(1, lead) + latency, window)
        for args in [
            (1, False, 1, 0),
            (False, 0, 1, 0),
            (100, 1, 0, 2),
            (10, 0, 1, -1),
            (500, 2, 1, 500),
            (2592001, 1, 1, 0),
            (1, 1, 0.2, 0),
            (60, None, 3, 5),
        ]:
            with self.assertRaises(ValueError):
                plan(*args)

    def test_extracted_agent_no_state_changes(self):
        with TemporaryDirectory() as td:
            with zipfile.ZipFile(io.BytesIO(skill_kit.package())) as z:
                z.extractall(td)
            base = Path(td) / "offerwatch"
            expected = {p: p.read_bytes() for p in base.rglob("*") if p.is_file()}

            def cli(args, code):
                r = subprocess.run(
                    [sys.executable, "-I", "-B", "scripts/watch.py", *args],
                    cwd=base,
                    capture_output=True,
                    timeout=10,
                    check=False,
                )
                self.assertEqual(r.returncode, code)
                return json.loads(r.stdout)

            args = ["plan", "--window", "86400", "--lead", "3600", "--latency", "15", "--first", "42885"]
            self.assertEqual(cli(args, 0), plan(86400, 3600, 15, 42885))
            for bad in (
                args[:-2],
                args + ["--approved"],
                args + ["--dir", td],
                ["demo", "--lead", "1"],
            ):
                self.assertEqual(cli(bad, 2), {"status": "invalid"})
            self.assertEqual(
                {p: p.read_bytes() for p in base.rglob("*") if p.is_file()}, expected
            )


class Android(unittest.TestCase):
    def test_private_receiver_and_single_permission(self):
        xml = ET.parse(ROOT / "examples/mobile/AndroidManifest.xml").getroot()
        key = "{http://schemas.android.com/apk/res/android}"
        self.assertEqual(
            [r.get(key + "name") for r in xml.findall("uses-permission")],
            ["android.permission.POST_NOTIFICATIONS"],
        )
        app = xml.find("application")
        self.assertEqual(app.get(key + "allowBackup"), "false")
        self.assertEqual(app.get(key + "debuggable"), "false")
        self.assertEqual(
            [(r.tag, r.get(key + "exported")) for r in app],
            [("activity", "true"), ("receiver", "false")],
        )
        self.assertEqual(xml.find("uses-sdk").get(key + "minSdkVersion"), "26")
        self.assertEqual(xml.find("uses-sdk").get(key + "targetSdkVersion"), "35")

    @unittest.skipUnless(shutil.which("java") and shutil.which("javac"), "JDK required")
    def test_java_rule(self):
        with TemporaryDirectory() as td:
            subprocess.run(
                [
                    "javac",
                    "--release",
                    "8",
                    "-Xlint:-options",
                    "-proc:none",
                    "-d",
                    td,
                    ROOT / "examples/mobile/src/org/offerwatch/lab/Rule.java",
                    ROOT / "optional/MobileRuleLab.java",
                ],
                check=True,
                timeout=35,
            )
            self.assertEqual(
                subprocess.check_output(
                    ["java", "-cp", td, "MobileRuleLab"], timeout=35
                ).strip(),
                b"958265",
            )
        for suffix in ("", "-repeat"):
            d = json.loads(
                (ROOT / ("results/closed-signal" + suffix + ".json")).read_bytes()
            )
            for w in d["rows"]:
                for window in w["windows"]:
                    terms = window["source"]["terms"]
                    self.assertIn(terms["minimum"], [99000, 100000])
                    self.assertEqual(terms["fee"], 15000)
                    self.assertEqual(
                        window["due"], 90000 if terms["before_coupon"] else 105000
                    )
