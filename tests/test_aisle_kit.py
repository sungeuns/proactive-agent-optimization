"""Verify the public Aisle file list and source-only, local and preview checks."""

import io
import re
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tools import aisle_kit as kit

MEMBERS = {
    "aisle.ko.html",
    "START.ko.md",
    "tools/launch.js",
    "tests/meet-clock.cjs",
    "tools/meter_demo.cjs",
    "examples/meter/carts.json",
    "tests/meter-demo.test.cjs",
    "pilot/dispatch.ko.md",
    "docs/dispatch.ko.html",
    "tools/dispatch_demo.cjs",
    "tools/dispatch_first.cjs",
    "tools/dispatch_holds.cjs",
    "examples/dispatch/offer.json",
    "examples/dispatch/observations.json",
    "tests/dispatch.test.cjs",
    "tests/dispatch-demo.test.cjs",
    "pilot/rung.ko.md",
    "tools/rung.js",
    "tools/rung_demo.cjs",
    "tools/rung_publish.cjs",
    "tools/rung_study.js",
    "tests/rung.test.cjs",
    "tests/rung-publish.test.cjs",
    "pilot/stamp.ko.md",
    "tools/stamp.js",
    "tools/stamp_agent.cjs",
    "tools/stamp_run.cjs",
    "tools/stamp_publish.cjs",
    "tools/stamp_replay.js",
    "tests/stamp.test.cjs",
    "tests/stamp-agent.test.cjs",
    "tests/stamp-publish.test.cjs",
    "docs/patrol.ko.html",
    "pilot/patrol.ko.md",
    "tools/patrol.cjs",
    "tools/patrol_feed.js",
    "tools/patrol_capture.cjs",
    "tools/patrol_signals.cjs",
    "tools/patrol_report.cjs",
    "examples/patrol/us-1.jsonl",
    "examples/patrol/us-2.jsonl",
    "examples/patrol/us-3.jsonl",
    "tests/patrol.test.cjs",
    "tests/patrol-feed.test.cjs",
    "tests/patrol-signals.test.cjs",
    "docs/switch.ko.html",
    "pilot/switch.ko.md",
    "tools/switch.php",
    "tools/switch_update.php",
    "tools/switch.cjs",
    "tools/switch_agent.cjs",
    "tools/switch_listen.cjs",
    "tools/switch_watch.cjs",
    "tools/switch_terms.cjs",
    "tools/switch_demo.cjs",
    "tests/switch.test.cjs",
    "tests/switch-agent.test.cjs",
    "tests/switch-watch.test.cjs",
    "tests/switch-demo.test.cjs",
    "docs/zone.ko.html",
    "pilot/zone.ko.md",
    "tools/zone.cjs",
    "tools/zone.php",
    "tools/zone_publish.cjs",
    "tools/zone_agent.cjs",
    "tools/zone_demo.cjs",
    "tests/zone.test.cjs",
    "tests/zone-agent.test.cjs",
    "tests/zone-pair.test.cjs",
    "tests/zone-publish.test.cjs",
    "docs/fare.ko.html",
    "pilot/fare.ko.md",
    "tools/fare.cjs",
    "tools/fare.php",
    "tools/fare_demo.cjs",
    "tests/fare.test.cjs",
    "tests/fare-agent.test.cjs",
    "tests/fare-tray.test.cjs",
    "tests/fare-demo.test.cjs",
    "docs/fold.ko.html",
    "pilot/fold.ko.md",
    "tools/fold.cjs",
    "tools/fold_demo.cjs",
    "tests/fold.test.cjs",
    "tests/fold-agent.test.cjs",
    "docs/tray.ko.html",
    "docs/tray-display.ko.html",
    "pilot/tray.ko.md",
    "tools/tray.cjs",
    "tools/tray_demo.cjs",
    "docs/refill.ko.html",
    "pilot/refill.ko.md",
    "tools/refill.cjs",
    "tools/refill_agent.cjs",
    "tools/refill_feed.cjs",
    "tools/refill_demo.cjs",
    "tests/refill.test.cjs",
    "tests/refill-feed.test.cjs",
    "tools/rejoin.cjs",
    "tools/rejoin_serve.cjs",
    "tools/rejoin_agent.cjs",
    "tools/rejoin.html",
    "tools/rejoin_ui.js",
    "examples/rejoin/offers.json",
    "pilot/rejoin.ko.md",
    "pilot/rejoin-agent.ko.md",
    "tests/rejoin.test.cjs",
    "tools/meter.php",
    "tools/meter.cjs",
    "tools/meter_watch.cjs",
    "pilot/meter.ko.md",
    "tests/meter.test.cjs",
    "tests/meter-watch.test.cjs",
    "tools/bounds.js",
    "tools/bounds_watch.cjs",
    "pilot/bounds.ko.md",
    "tests/bounds.test.cjs",
    "tests/bounds-watch.test.cjs",
    "tools/frontier_routes.cjs",
    "tests/frontier-routes.test.cjs",
    "tools/frontier_groups.cjs",
    "pilot/frontier-groups.ko.md",
    "tests/frontier-groups.test.cjs",
    "tools/frontier.js",
    "tools/frontier_agent.cjs",
    "tests/frontier.test.cjs",
    "tests/frontier-agent.test.cjs",
    "tools/mixed.js",
    "tools/mixed_agent.py",
    "pilot/mixed-python.ko.md",
    "tests/mixed.test.cjs",
    "tests/test_mixed_agent.py",
    "tests/test_mixed_cross.py",
    "tools/meet.js",
    "tests/meet.test.cjs",
    "tools/carry.js",
    "tools/carry_agent.cjs",
    "tests/carry.test.cjs",
    "tools/mend.js",
    "tools/mend_agent.cjs",
    "tests/mend.test.cjs",
    "tools/when.js",
    "tools/when_agent.cjs",
    "tests/when.test.cjs",
    "tests/when-agent.test.cjs",
    "tools/aisle.js",
    "tools/aisle_agent.cjs",
    "tools/aisle_folder.cjs",
    "tools/twin.js",
    "tools/patience.js",
    "tools/pricewindow.js",
    "tools/pricewindow_agent.cjs",
    "examples/twin/pricewindow-third.csv",
    "tests/aisle.test.cjs",
    "tests/aisle-folder.test.cjs",
}


class AisleKit(unittest.TestCase):
    def test_public_members_and_local_links(self):
        data = kit.package()
        self.assertEqual(data, kit.package())
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            self.assertIsNone(archive.testzip())
            self.assertEqual(
                archive.namelist(), ["OfferWatch-Aisle/" + n for n in sorted(MEMBERS)]
            )
            for entry in archive.infolist():
                self.assertEqual(entry.external_attr >> 16, 0o100644)
                self.assertEqual(entry.date_time, (1980, 1, 1, 0, 0, 0))
                member = entry.filename.split("/", 1)[1]
                if member == "START.ko.md":
                    content = (kit.ROOT / "pilot/aisle.ko.md").read_bytes()
                    expected = content.replace(
                        b"../docs/aisle.ko.html", b"aisle.ko.html"
                    ).replace(b"../examples/twin/", b"examples/twin/")
                else:
                    original = (
                        "docs/aisle.ko.html" if member == "aisle.ko.html" else member
                    )
                    expected = (kit.ROOT / original).read_bytes()
                self.assertEqual(archive.read(entry), expected)
            guide = archive.read("OfferWatch-Aisle/START.ko.md").decode()
            self.assertIn("aisle.ko.html", guide)
            for dest in re.findall(r"\]\(([^)]+)\)", guide):
                if not dest.startswith("https://"):
                    self.assertIn(dest.partition("#")[0], MEMBERS)


class AisleKitFixture(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.enterContext(patch.object(kit, "ROOT", root))
        self.enterContext(
            patch.object(kit, "ZIP", root / "artifacts/OfferWatch-Aisle.zip")
        )
        for key in (*kit.FILES, "docs/aisle.ko.html", "pilot/aisle.ko.md"):
            path = root / key
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_text(key, encoding="utf-8")
        (root / "pilot/aisle.ko.md").write_text(
            "[실습](../docs/aisle.ko.html#read) ../examples/twin/pricewindow-third.csv",
            encoding="utf-8",
        )
        self.enterContext(redirect_stdout(io.StringIO()))
        self.enterContext(redirect_stderr(io.StringIO()))

    def test_paths_and_check_never_writes(self):
        data = kit.package()
        self.assertEqual(
            kit.guide().decode(),
            "[실습](aisle.ko.html#read) examples/twin/pricewindow-third.csv",
        )
        preview = kit.ROOT / kit.ZIP.name
        kit.ZIP.parent.mkdir()
        for copies in ((), (kit.ZIP,), (preview,), (preview, kit.ZIP)):
            with self.subTest(copies=copies):
                for path in copies:
                    path.write_bytes(data)
                with patch.object(Path, "write_bytes", side_effect=AssertionError):
                    kit.main(["--check"])
                for path in copies:
                    path.write_bytes(b"stale")
                    with self.assertRaises(SystemExit) as err:
                        kit.main(["--check"])
                    self.assertEqual(err.exception.code, 1)
                    self.assertEqual(path.read_bytes(), b"stale")
                    path.write_bytes(data)
                for path in copies:
                    path.unlink()

    def test_no_unlisted_inputs_empty_files_or_symlinks(self):
        private = kit.ROOT / "examples/twin/private.csv"
        private.write_bytes(b"private")
        with zipfile.ZipFile(io.BytesIO(kit.package())) as archive:
            self.assertEqual(len(archive.infolist()), len(MEMBERS))
            self.assertNotIn(
                "OfferWatch-Aisle/examples/twin/private.csv", archive.namelist()
            )
        source = kit.ROOT / "examples/twin/pricewindow-third.csv"
        source.write_bytes(b" ")
        with self.assertRaises(ValueError):
            kit.package()
        source.unlink()
        with self.assertRaises(ValueError):
            kit.package()
        source.symlink_to(private)
        with self.assertRaises(ValueError):
            kit.package()
