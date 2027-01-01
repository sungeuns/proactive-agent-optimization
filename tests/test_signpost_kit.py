"""The unpacked kit must run without the source checkout or an installed shop."""

import io
import re
import subprocess
import unittest
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tools import pack_woo, signpost_page, signpost_plugin
from tools import signpost_kit as kit

EXPECTED = (
    "START.ko.md",
    "docs/signpost.ko.html",
    "examples/signpost/public.json",
    "examples/signpost/demo.cjs",
    "tools/signpost.cjs",
    "tests/signpost.test.cjs",
    "plugins/offerwatch-prices-0.1.0.zip",
    "plugins/offerwatch-signpost-0.1.0.zip",
)
PREFIX = "OfferWatch-Signpost/"


class SignpostKit(unittest.TestCase):
    def test_deterministic_self_contained_manifest(self):
        data = kit.package()
        self.assertEqual(data, kit.package())
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(z.namelist(), sorted(PREFIX + k for k in EXPECTED))
            for info in z.infolist():
                self.assertEqual(info.external_attr >> 16, 0o100644)
                self.assertEqual(info.date_time, (1980, 1, 1, 0, 0, 0))
                self.assertGreater(info.file_size, 0)
            start = z.read(PREFIX + "START.ko.md").decode()
            self.assertNotIn("](../", start)
            for target in re.findall(r"\]\(([^)]+)\)", start):
                self.assertIn(PREFIX + target, z.namelist())
            page = z.read(PREFIX + "docs/signpost.ko.html")
            self.assertEqual(page, signpost_page.PAGE.read_bytes())
            self.assertEqual(page, signpost_page.build())
            self.assertIn(b"connect-src 'none'", page)
            self.assertNotIn(b"<script src=", page)

    def test_both_wordpress_plugins_built_from_current_sources(self):
        with zipfile.ZipFile(io.BytesIO(kit.package())) as bundle:
            for name, package, files in (
                ("offerwatch-prices", pack_woo.price_package, pack_woo.PRICE_FILES),
                ("offerwatch-signpost", signpost_plugin.package, signpost_plugin.FILES),
            ):
                archive = bundle.read(PREFIX + "plugins/" + name + "-0.1.0.zip")
                self.assertEqual(archive, package())
                with zipfile.ZipFile(io.BytesIO(archive)) as inner:
                    self.assertIsNone(inner.testzip())
                    self.assertEqual(inner.namelist(), list(files))
                    for path in files:
                        self.assertEqual(
                            inner.read(path),
                            (kit.ROOT / "woocommerce" / path).read_bytes(),
                        )

    def test_extracted_reader_and_controls(self):
        with (
            TemporaryDirectory() as tmp,
            zipfile.ZipFile(io.BytesIO(kit.package())) as archive,
        ):
            for path in EXPECTED:
                archive.extract(PREFIX + path, tmp)
            for args in (
                ["examples/signpost/demo.cjs"],
                ["--test", "tests/signpost.test.cjs"],
            ):
                result = subprocess.run(
                    ["node", *args],
                    cwd=Path(tmp) / kit.NAME,
                    capture_output=True,
                    check=False,
                    text=True,
                    timeout=30,
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertTrue(result.stdout.strip())

    def test_reject_non_regular_and_empty_source(self):
        with (
            TemporaryDirectory() as tmp,
            patch.object(kit, "ROOT", Path(tmp).resolve()),
        ):
            source = kit.ROOT / kit.GUIDE
            source.parent.mkdir()
            source.touch()
            with self.assertRaises(ValueError):
                kit.package()
            source.unlink()
            source.symlink_to(kit.ROOT)
            with self.assertRaises(ValueError):
                kit.package()
