"""Exercise the seller archive, buyer CLI and delayed rechecks without any requests."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from optional import catch_renew_watchtray_kit as kit
from tools import offerwatch_renew_nowfeed_cli as seller
from tools import offerwatch_renew_watchtray as tray
from tools import offerwatch_renew_watchtray_desk as desk
from tools import offerwatch_renew_watchtray_signal as hint


class PrivateHint(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root = Path(td.name)
        self.path = self.root / "one.db"
        self.files = kit.files()
        self.base = json.loads(self.files["example-enroll.json"])
        self.low = json.loads(self.files["example-check.json"])
        store = self.files["store.jsonl"]
        self.clock = json.loads(store.splitlines()[-1])["at"]
        with zipfile.ZipFile(
            io.BytesIO(
                seller.build(
                    "https://shop.example/demo/",
                    "Demo",
                    store,
                    seller.APPROVE,
                    hints=True,
                )
            )
        ) as site:
            self.drops = site.read("drops.jsonl").splitlines(True)
        self.enroll()

    def enroll(self):
        tray.apply(self.path, "enroll", self.base, lambda: self.base["quote"]["at"])

    def ask(self, body):
        return hint.screen(self.path, body, lambda: self.clock)

    def test_first_and_repeated(self):
        a, b = self.drops[:2]
        state = desk.read(self.path)
        self.assertEqual(self.ask(b""), {"status": "idle"})
        self.assertEqual(self.ask(a), {"status": "recheck"})
        self.assertEqual(self.ask(a + b), {"status": "recheck"})
        self.assertEqual(self.ask(b), {"status": "idle"})
        self.assertEqual(state, desk.read(self.path))
        v = tray.apply(self.path, "check", self.low, lambda: self.low["quote"]["at"])
        self.assertTrue(v["alert"])
        self.assertEqual(self.ask(a + b), {"status": "idle"})
        tray.apply(
            self.path, "dismiss", tray.receipt(v), lambda: self.low["quote"]["at"]
        )
        self.assertEqual(self.ask(a + b), {"status": "idle"})
        self.assertEqual(self.ask(b"".join(self.drops)), {"status": "recheck"})
        tray.apply(self.path, "retire", {})
        self.assertEqual(self.ask(a + b), {"status": "retired"})

    def test_single_persistent_watcher(self):
        self.assertEqual(len(self.drops), 50)
        self.assertEqual(
            sum(self.ask(d) == {"status": "recheck"} for d in self.drops), 40
        )
        # Force all 50 notices to arrive at once after the offer closed.
        self.assertEqual(self.ask(b"".join(self.drops)), {"status": "recheck"})
        h = desk.WIRE.History("Demo")
        for line in self.files["store.jsonl"].splitlines():
            h.record(**json.loads(line))
        self.assertEqual(
            tray.apply(
                self.path, "check", desk.fixture(h.head, self.clock), lambda: self.clock
            ),
            {"status": "high"},
        )
        self.assertEqual(self.ask(b"".join(self.drops)), {"status": "idle"})

    def test_cli(self):
        app = self.root / "WatchTray.pyz"
        app.write_bytes(self.files["WatchTray.pyz"])
        self.path = self.root / "cli.db"
        t = 1600000000000
        h = desk.WIRE.History("Demo")
        before = h.record(t, 289000)
        self.base = dict(channel="Demo", cap=280000, **desk.fixture(before, t))
        self.enroll()
        a = seller.jsonl([seller.drops.hint(before, h.record(t + 1, 279400))])
        for raw, code, out in [(a, 0, b'{"status":"recheck"}\n'), (a + a, 2, b"")]:
            proc = subprocess.run(
                [sys.executable, "-B", "-I", "-S", app, "trigger", self.path],
                input=raw,
                capture_output=True,
                timeout=10,
                check=False,
            )
            self.assertEqual((proc.returncode, proc.stdout), (code, out))

    def test_conflicts(self):
        a, b = self.drops[:2]
        first = json.loads(a)
        for changes in [
            {"channel": "else"},
            {"previous": 290000},
            {"at": self.clock + 1},
            {"amount": True},
        ]:
            with self.assertRaises(ValueError):
                self.ask(json.dumps(first | changes).encode())
        for body in [a + b + a, a + a, a + b"{}", a + b"\n"]:
            with self.assertRaises(ValueError):
                self.ask(body)
