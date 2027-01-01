"""Run the in-memory Sentry distribution in a private, non-ASCII directory."""

import base64
import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from optional import catch_renew_sentry_kit as kit
from tools import offerwatch_renew_sentry_app as app


class SentryKit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.payload = kit.bundle()

    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory(prefix="비공개 장부 "))
        self.home = Path(tmp).resolve()
        self.assertEqual(self.home.stat().st_mode & 0o777, 0o700)
        self.folder = self.home / "판매자 실습"
        self.folder.mkdir(mode=0o700)
        with zipfile.ZipFile(io.BytesIO(self.payload)) as archive:
            self.assertCountEqual(
                archive.namelist(),
                [
                    "04524.csv",
                    "63122.csv",
                    "OfferWatch-Sentry.pyz",
                    "host.py",
                    "시작.ko.md",
                    "renew-sentry-mcp.ko.md",
                    "renew-runner.ko.md",
                ],
            )
            archive.extractall(self.folder)

    def invoke(self, program, *args):
        result = subprocess.run(
            [sys.executable, "-I", "-S", "-B", self.folder / program, *args],
            cwd=self.home,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=6,
            check=True,
        )
        self.assertEqual(result.stderr, "")
        return result.stdout.strip()

    def test_screen_contains_current_distribution(self):
        screen = kit.screen()
        self.assertEqual(kit.UI.read_bytes(), screen)
        self.assertIn(base64.b64encode(self.payload), screen)
        self.assertEqual((self.folder / kit.APP.name).read_bytes(), kit.app.package())

    def test_historical_samples_have_different_delivered_price_thresholds(self):
        for zone, minimum in (("04524", 100000), ("63122", 100001)):
            with self.subTest(zone=zone):
                csv = self.folder / (zone + ".csv")
                result = json.loads(self.invoke(kit.APP.name, "runner", "inspect", csv))
                self.assertEqual(
                    result,
                    {
                        "status": "observed",
                        "missing": 0,
                        "rows": 4,
                        "revision": 5,
                        "minimum": minimum,
                        "maximum": 103999,
                    },
                )
                result = json.loads(
                    self.invoke(kit.APP.name, "runner", "compare", csv, "100000")
                )
                self.assertEqual(result["mode"], "history")
                visits = result["visits"]
                self.assertEqual(
                    set(visits),
                    {
                        "html",
                        "offers",
                        "early",
                        "late",
                        "both",
                        "text",
                        "marked",
                        "csv",
                    },
                )
                for mode, (status, reads, size) in visits.items():
                    expected = (
                        "incomplete" if mode in ("html", "offers", "late") else "ask"
                    )
                    self.assertEqual(status, "skip" if zone == "63122" else expected)
                    self.assertEqual(
                        reads, {"early": 2, "late": 2, "both": 3}.get(mode, 1)
                    )
                    self.assertGreater(size, 0)
                self.assertEqual(visits["csv"][2], len(csv.read_bytes()))

    def test_preflight_releases_grant_then_cancels_invalid_price(self):
        private = self.home / "개인 모의 자료"
        private.mkdir(mode=0o700)
        key, csv, db = app.example(private, "63122", app.w.now())
        initial = app.w.inbox(db)
        self.assertEqual(
            (initial["status"], initial["revision"], initial["total"]),
            ("ready", 3, 100000),
        )
        self.assertEqual(self.invoke("host.py", db, csv), "requires_display_host")
        self.assertEqual(app.w.inbox(db), initial)
        with app.w.local(db, readonly=True) as ledger:
            event = ledger["display"]["event"]
            self.assertIsNone(ledger["display"]["current"])
            self.assertNotIn("receipt", ledger)
            self.assertEqual(ledger["anchor"], 1)
        self.assertEqual(app.show.receipt(db, event), app.w.EMPTY)
        # The preflight did not consume the item. The next process sees the new fee.
        stamp = app.w.now()
        app.publish(csv, key, [4, stamp, 96000, 4001, True, stamp + 23000])
        self.assertEqual(self.invoke("host.py", db, csv), "cancel")
        self.assertEqual(app.w.inbox(db), app.w.EMPTY)
        self.assertEqual(app.show.receipt(db, event), app.w.EMPTY)
        self.assertEqual(app.show.claim(db), app.w.EMPTY)
        with app.w.local(db, readonly=True) as ledger:
            self.assertTrue(ledger["active"])
            self.assertEqual((ledger["anchor"], ledger["min_revision"]), (1, 4))
            self.assertIsNone(ledger["pending"])
            self.assertNotIn("display", ledger)
            self.assertNotIn("receipt", ledger)
