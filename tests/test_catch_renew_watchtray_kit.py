"""Test kit on a local clock, including a cancelled permission in transit."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from optional import catch_renew_watchtray_kit as kit
from optional import catch_renew_watchtray_replay as replay
from tools import offerwatch_renew_watchtray as tray
from tools import offerwatch_renew_watchtray_desk as desk


class KitTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.path = self.root / "private.db"

    def test_offline(self):
        packet = kit.bundle()
        with zipfile.ZipFile(io.BytesIO(packet)) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(len(z.namelist()), 7)
            self.assertNotIn(b"../docs", z.read("README.ko.md"))
            self.assertIn(
                b"renew-watchtray.ko.html", z.read("renew-watchtray-results.ko.html")
            )
            self.assertEqual(len(z.read("store.jsonl").splitlines()), 106)
            z.extractall(self.root)
        app = [sys.executable, "-B", "-I", "-S", "WatchTray.pyz"]
        result = subprocess.run(
            [
                *app,
                "build",
                "https://shop.example/demo/",
                "Demo",
                "--approve-public-history",
                "--drops",
            ],
            input=(self.root / "store.jsonl").read_bytes(),
            capture_output=True,
            cwd=self.root,
            timeout=20,
            check=True,
        )
        with zipfile.ZipFile(io.BytesIO(result.stdout)) as feed:
            self.assertIsNone(feed.testzip())
            self.assertEqual(len(feed.namelist()), 98)
            self.assertIn(b"/demo/offer-96.html", feed.read("atom.xml"))
        inp = json.loads((self.root / "example-enroll.json").read_bytes())
        q = inp["quote"]
        tray.apply(self.path, "enroll", inp, lambda: q["at"])
        event = json.loads((self.root / "example-check.json").read_bytes())
        view = tray.apply(self.path, "check", event, lambda: event["quote"]["at"])
        self.assertTrue(view["alert"])
        self.assertEqual(view["amount"], 279400)
        for op, expected in [
            ("status", "waiting"),
            ("retire", "retired"),
            ("status", "retired"),
        ]:
            result = subprocess.run(
                [*app, op, self.path.name],
                input=b"{}",
                capture_output=True,
                cwd=self.root,
                timeout=20,
                check=True,
            )
            self.assertEqual(json.loads(result.stdout), {"status": expected})

    def test_review_before_showing(self):
        s = desk.Desk(self.path)
        view = s.send("next", None)["view"]
        t = tray.receipt(view)
        self.assertEqual(
            desk.review(self.path, t, lambda: t["until"])["status"], "expired"
        )
        self.assertEqual(s.send("review", t)["view"]["status"], "card")
        current = s.send("next", None)["view"]
        self.assertFalse(current["alert"])
        self.assertEqual(s.send("review", t)["view"]["status"], "hold")
        t2 = tray.receipt(current)
        self.assertEqual(s.send("dismiss", t2)["view"]["status"], "hidden")
        self.assertEqual(s.send("review", t2)["view"]["status"], "hidden")
        self.assertEqual(s.send("retire", None)["view"]["status"], "retired")
        self.assertEqual(s.send("review", t)["view"]["status"], "retired")

    def test_retired_between_commit_and_response(self):
        session = desk.Desk(self.path)
        now = tray.stamp()
        event = desk.fixture(session.history.record(now, 279400), now)

        def interrupt(point):
            if point == "saved":
                tray.apply(self.path, "retire", {})

        out = tray.apply(self.path, "check", event, mark=interrupt)
        self.assertTrue(out["alert"])
        self.assertEqual(desk.review(self.path, tray.receipt(out))["status"], "retired")

    def test_alternative_policies(self):
        data = replay.replay(kit.lab.frozen())
        self.assertEqual(
            data["policies"],
            {"card": [32, 3], "reserve": [29, 0], "retry": [32, 3], "every": [32, 3]},
        )
        self.assertEqual(
            data["dismiss"],
            {
                "amount": {"miss": ["return"], "repeat": ["lower"]},
                "product": {"miss": ["return", "other"], "repeat": []},
                "entry": {"miss": [], "repeat": []},
            },
        )
        self.assertEqual(data["reopen"]["0.5"], {"card": 25, "reserve": 23.5})
