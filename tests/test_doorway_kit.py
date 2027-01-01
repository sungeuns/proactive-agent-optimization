"""Check the offline Doorway reader and the two local plugin manifests."""

import io
import re
import subprocess
import unittest
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tools import doorway_kit as kit
from tools import doorway_plugin, pack_woo

PREFIX = "OfferWatch-Doorway/"
EXPECTED = (
    "START.ko.md",
    "docs/doorway.ko.html",
    "examples/doorway/demo.cjs",
    "tools/doorway.cjs",
    "tools/doorway_budget.cjs",
    "tests/doorway-budget.test.cjs",
    "tools/signpost.cjs",
    "tests/doorway.test.cjs",
    "plugins/offerwatch-prices-0.1.0.zip",
    "plugins/offerwatch-doorway-0.1.0.zip",
)


class DoorwayKit(unittest.TestCase):
    def test_exact_reproducible_manifest_and_local_links(self):
        data = kit.package()
        self.assertEqual(data, kit.package())
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            self.assertIsNone(archive.testzip())
            self.assertEqual(archive.namelist(), sorted(PREFIX + k for k in EXPECTED))
            for info in archive.infolist():
                self.assertEqual(info.external_attr >> 16, 0o100644)
                self.assertEqual(info.date_time, (1980, 1, 1, 0, 0, 0))
                self.assertGreater(info.file_size, 0)
            guide = archive.read(PREFIX + "START.ko.md").decode()
            self.assertNotIn("](../", guide)
            for target in re.findall(r"\]\(([^)]+)\)", guide):
                self.assertIn(PREFIX + target, archive.namelist())
            for name in EXPECTED:
                if name.startswith("plugins/"):
                    self.assertIn(Path(name).name, guide)
                elif name != "START.ko.md":
                    self.assertEqual(
                        archive.read(PREFIX + name), (kit.ROOT / name).read_bytes()
                    )
            page = archive.read(PREFIX + "docs/doorway.ko.html").decode()
            self.assertNotRegex(page, r"(?i)<script\b[^>]*\bsrc\s*=")
            self.assertIn("connect-src 'none'", page)

    def test_two_local_plugins_equal_source_manifests(self):
        with zipfile.ZipFile(io.BytesIO(kit.package())) as outer:
            for filename, build, sources in (
                ("offerwatch-prices", pack_woo.price_package, pack_woo.PRICE_FILES),
                ("offerwatch-doorway", doorway_plugin.package, doorway_plugin.FILES),
            ):
                payload = outer.read(PREFIX + "plugins/" + filename + "-0.1.0.zip")
                self.assertEqual(payload, build())
                with zipfile.ZipFile(io.BytesIO(payload)) as inner:
                    self.assertIsNone(inner.testzip())
                    self.assertEqual(inner.namelist(), list(sources))
                    for name in sources:
                        self.assertEqual(
                            inner.getinfo(name).external_attr >> 16, 0o100644
                        )
                        self.assertEqual(
                            inner.read(name),
                            (kit.ROOT / "woocommerce" / name).read_bytes(),
                        )

    def test_extracted_example_and_tests_without_checkout(self):
        with (
            TemporaryDirectory() as tmp,
            zipfile.ZipFile(io.BytesIO(kit.package())) as archive,
        ):
            for filename in EXPECTED:
                archive.extract(PREFIX + filename, tmp)
            for args in (
                ["examples/doorway/demo.cjs"],
                [
                    "--test",
                    "--test-isolation=none",
                    "tests/doorway.test.cjs",
                    "tests/doorway-budget.test.cjs",
                ],
            ):
                with self.subTest(command=args):
                    result = subprocess.run(
                        ["node", *args],
                        cwd=Path(tmp) / kit.NAME,
                        check=False,
                        capture_output=True,
                        text=True,
                        timeout=30,
                    )
                    self.assertEqual(
                        result.returncode, 0, result.stdout + result.stderr
                    )
                    self.assertTrue(result.stdout.strip())

    def test_reject_missing_empty_and_indirect_sources(self):
        with (
            TemporaryDirectory() as tmp,
            patch.object(kit, "ROOT", Path(tmp).resolve()),
            patch.object(kit, "FILES", (kit.GUIDE,)),
        ):
            source = kit.ROOT / kit.GUIDE
            source.parent.mkdir()
            with self.assertRaises(ValueError):
                kit.package()
            source.touch()
            with self.assertRaises(ValueError):
                kit.package()
            other = kit.ROOT / "private.txt"
            other.write_text("outside the public manifest")
            source.unlink()
            source.symlink_to(other)
            with self.assertRaises(ValueError):
                kit.package()
