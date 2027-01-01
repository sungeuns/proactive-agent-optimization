"""Exercise claims, durable holds, and the isolated four-file demo."""

import json
import shutil
import sqlite3
import subprocess
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier

from tools.lantern_knock_store import Watch

ROOT = Path(__file__).resolve().parents[1]
KEY = ("sample-shop", "grant-1", "LEAD-B")
EVENT = {"sku": KEY[2], "seq": 42}


class KnockStore(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "sample.db"
        self.db = self.connect()

    def connect(self):
        db = sqlite3.connect(self.path)
        self.addCleanup(db.close)
        return db

    def enroll(self):
        return Watch.enroll(self.db, *KEY, 0, 10000, allowed=True)

    def test_bindings_permission_and_malformed_signals(self):
        with self.assertRaises(ValueError):
            Watch.enroll(self.db, *KEY, 0, 10000, allowed=1)
        watch = self.enroll()
        for index in range(3):
            key = list(KEY)
            key[index] = "other"
            with self.assertRaises(ValueError):
                Watch(self.db, *key)
        with self.assertRaises(ValueError):
            self.enroll()
        for shop, topic, event in (
            ("other", "start", EVENT),
            (KEY[0], "edit", EVENT),
            (KEY[0], "start", dict(EVENT, sku="OTHER")),
        ):
            self.assertFalse(watch.signal(shop, topic, event, 100, allowed=True))
        before = watch.state()
        self.assertEqual((before["due"], before["previous"]), (10500, 0))
        for payload in (dict(EVENT, price=1), dict(EVENT, seq=True), {}):
            with self.assertRaises(ValueError):
                watch.signal(KEY[0], "start", payload, 200, allowed=True)
            self.assertEqual(watch.state(), before)

    def test_reopen_duplicate_reverse_and_two_check_cap(self):
        watch = self.enroll()
        self.assertTrue(watch.signal(KEY[0], "start", EVENT, 2000, allowed=True))
        self.db.close()
        restored = Watch(self.connect(), *KEY)
        self.assertEqual(restored.state()["due"], 2000)
        ticket = restored.claim(2000, allowed=True)
        self.assertTrue(restored.finish(ticket, 2100, 6000, allowed=True))
        for seq in (42, 41):
            self.assertFalse(
                restored.signal(
                    KEY[0], "start", dict(EVENT, seq=seq), 2200, allowed=True
                )
            )
        self.assertIsNone(restored.claim(6499, allowed=True))
        next_ticket = restored.claim(6500, allowed=True)
        self.assertFalse(restored.finish(ticket, 6501, candidate=True, allowed=True))
        self.assertTrue(restored.finish(next_ticket, 6600, 7000, allowed=True))
        self.assertEqual(restored.state()["stage"], "closed")
        self.assertIsNone(restored.claim(7500, allowed=True))
        self.assertFalse(
            restored.signal(KEY[0], "start", dict(EVENT, seq=43), 8000, allowed=True)
        )
        self.assertEqual(restored.state()["used"], 2)

    def test_crash_does_not_replay_or_grant_cart(self):
        watch = self.enroll()
        old = watch.claim(10500, allowed=True)
        self.db.close()
        resumed = Watch(self.connect(), *KEY)
        self.assertIsNone(resumed.claim(11000, allowed=True))
        self.assertFalse(resumed.finish(old, 11000, candidate=True, allowed=True))
        self.assertFalse(resumed.finish(None, 11000, candidate=True, allowed=True))
        self.assertFalse(resumed.signal(KEY[0], "start", EVENT, 11000, allowed=True))
        state = resumed.state()
        self.assertEqual(
            (state["stage"], state["used"], state["cart"]), ("checking", 1, 0)
        )

    def test_competing_connections(self):
        self.enroll()
        barrier = Barrier(2)

        def compete():
            with closing(sqlite3.connect(self.path)) as db:
                w = Watch(db, *KEY)
                barrier.wait(timeout=10)
                return w.claim(10500, allowed=True) is not None

        with ThreadPoolExecutor(2) as pool:
            futures = [pool.submit(compete) for _ in range(2)]
            self.assertEqual(sum(f.result() for f in futures), 1)
        self.assertEqual(Watch(self.db, *KEY).state()["used"], 1)

    def test_revoke_while_checking_is_final(self):
        watch = self.enroll()
        token = watch.claim(10500, allowed=True)
        other = Watch(self.connect(), *KEY)
        other.revoke()
        self.assertFalse(watch.finish(token, 10600, candidate=True, allowed=True))
        self.assertIsNone(other.claim(10601, allowed=True))
        self.assertEqual(watch.state()["cart"], 0)
        self.assertEqual(watch.state()["stage"], "revoked")
        with self.assertRaises(ValueError):
            self.enroll()

    def test_host_denial_overrides_clock(self):
        watch = self.enroll()
        token = watch.claim(10500, allowed=True)
        self.assertFalse(watch.finish(token, 1, candidate=True, allowed=False))
        self.assertEqual(watch.state()["stage"], "revoked")
        self.assertIsNone(watch.claim(10600, allowed=True))

    def test_stale_clock_and_exclusive_expiry(self):
        watch = self.enroll()
        token = watch.claim(10500, allowed=True)
        with self.assertRaises(ValueError):
            watch.finish(token, 10499, candidate=True, allowed=True)
        self.assertFalse(watch.finish(token, 14000, candidate=True, allowed=True))
        self.assertEqual(watch.state()["stage"], "expired")
        self.assertIsNone(watch.claim(10500, allowed=True))
        self.assertEqual(watch.state()["cart"], 0)

    def test_cart_reserved_once(self):
        watch = self.enroll()
        token = watch.claim(10500, allowed=True)
        self.assertTrue(watch.finish(token, 10600, candidate=True, allowed=True))
        self.assertFalse(watch.finish(token, 10600, candidate=True, allowed=True))
        other = Watch(self.connect(), *KEY)
        self.assertEqual(other.state()["cart"], 1)
        self.assertIsNone(other.claim(10601, allowed=True))

    def test_example_in_minimal_package(self):
        dest = self.path.parent / "kit"
        example = "examples/lantern/knock.py"
        for relative in (
            example,
            "tools/lantern_forecast.py",
            "tools/lantern_knock.py",
            "tools/lantern_knock_store.py",
        ):
            path = dest / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / relative, path)
        cmd = [sys.executable, "-I", "-B", str(dest / example)]
        data = json.loads(subprocess.check_output(cmd, cwd=dest, timeout=10))
        self.assertEqual(
            [
                data[k]
                for k in (
                    "initial_ms",
                    "advanced_ms",
                    "next_ms",
                    "public_checks",
                    "cart_reserved",
                )
            ],
            [10500, 2000, 6500, 2, 1],
        )
        self.assertTrue(data["held_on_reopen"])
        for key in (
            "execute",
            "notify",
            "accepted_duplicate",
            "accepted_older",
            "accepted_after_revoke",
        ):
            self.assertIs(data[key], False)
        bad = subprocess.run(
            cmd + ["unexpected"], cwd=dest, capture_output=True, timeout=10, check=False
        )
        self.assertNotEqual(bad.returncode, 0)
        self.assertFalse(bad.stdout)
