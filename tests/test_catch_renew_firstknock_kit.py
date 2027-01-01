"""Unpack both archives and run the same offline steps as the local store guide."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from optional import catch_renew_firstknock_kit as kit


class Kit(unittest.TestCase):
    def test_readme(self):
        with (
            zipfile.ZipFile(io.BytesIO(kit.bundle())) as z,
            tempfile.TemporaryDirectory() as td,
        ):
            self.assertEqual(len(z.namelist()), 9)
            self.assertTrue(all(Path(n).name == n for n in z.namelist()))
            self.assertIsNone(z.testzip())
            z.extractall(td)
            root = Path(td)

            def command(name, stdin=b""):
                return json.loads(
                    subprocess.check_output(
                        [sys.executable, "-B", "-S", name + ".py"],
                        cwd=root,
                        input=stdin,
                    )
                )

            observed = json.loads(z.read("observed.json"))
            self.assertEqual(command("Group"), observed["groupDemo"])
            self.assertEqual(command("Listen"), observed["offlineDemo"])
            self.assertEqual(command("Knock", z.read("wake.json"))["action"], "refresh")
            self.assertEqual(command("Knock", b"{}"), {"action": "hold"})
            self.assertIn("(renew-firstknock.ko.html)", z.read("README.ko.md").decode())
            with zipfile.ZipFile(root / "offerwatch-firstknock.zip") as wp:
                file = "offerwatch-firstknock/offerwatch-firstknock.php"
                self.assertEqual(wp.namelist(), [file])
                self.assertEqual(wp.read(file), kit.source("woocommerce/" + file))

    def test_no_contact(self):
        with (
            zipfile.ZipFile(io.BytesIO(kit.bundle())) as z,
            tempfile.TemporaryDirectory() as td,
        ):
            z.extractall(td)
            opt = json.loads(z.read("watch.json"))
            opt["enabled"] = False
            (Path(td) / "off.json").write_text(json.dumps(opt))
            out = subprocess.check_output(
                [
                    sys.executable,
                    "-B",
                    "-S",
                    "Listen.py",
                    "--port",
                    "8080",
                    "--watch",
                    "off.json",
                ],
                cwd=td,
            )
            self.assertEqual(json.loads(out), {"step": 1, "action": "off"})
