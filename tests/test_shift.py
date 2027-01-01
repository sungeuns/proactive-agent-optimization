"""Bounded timing permission, durable restart, stale data, and local file handling."""

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from tools import shift as s
from tools import shift_demo as demo
from tools import shift_kit as kit
from tools.agenda_demo import BASE, Local, offer, policy


class Shift(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.store = self.root / "store"
        self.store.mkdir(mode=0o700)
        self.home = self.root / "personal"
        self.now = BASE * 1000
        clock = patch.object(s.c, "millis", lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)
        self.grant = policy() | {"reads": 2, "cadence": 60}
        self.path = self.store / "11.json"

    def packet(self, n=1, delta=20):
        return demo.snapshot(n, self.now, None if delta is None else BASE + delta)

    def begin(self, moves=4, with_schedule=True):
        if with_schedule:
            demo.replace(self.store, self.packet())
        s.begin(self.home, self.grant, self.store, moves)
        r = s.serve(
            self.home, lambda _: Local(offer(BASE, BASE + 22, BASE + 30)), once=True
        )
        self.assertEqual(r["next"], (BASE + (21 if with_schedule else 60)) * 1000)
        self.assertEqual([r["spent"], r["reads"], r["alerts"]], [0, 1, []])
        self.now += 1000

    def test_offline_package(self):
        body = kit.package()
        with zipfile.ZipFile(io.BytesIO(body)) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(
                z.read(kit.PLUGIN), (kit.ROOT / "woocommerce" / kit.PLUGIN).read_bytes()
            )
            self.assertEqual(z.read(kit.base.PLUGIN), kit.base.cart_only())
        p = self.root / "trial.zip"
        p.write_bytes(body)
        data = json.loads(
            subprocess.check_output([sys.executable, "-I", "-B", p, "demo"])
        )
        self.assertEqual(data, demo.demo())
        for mode, second, alerts in (
            ("fixed", 40, 0),
            ("once", 11, 0),
            ("latest", 21, 1),
            ("restart", 21, 1),
        ):
            row = data[mode]
            self.assertEqual(
                [row[k] for k in ("second_s", "reads", "carts", "alerts", "again")],
                [second, 2, alerts, alerts, 0],
            )

    def test_rapid_updates_and_older_replay(self):
        self.begin()
        for n, delta, action, used in (
            (2, 9, "moved", 1),
            (3, 9, "unchanged", 1),
            (4, None, "fallback", 2),
            (5, 13, "moved", 3),
            (6, 20, "moved", 4),
        ):
            demo.replace(self.store, self.packet(n, delta))
            r = s.refresh(self.home)
            self.assertEqual((r["state"], r["revision"], r["used"]), (action, n, used))
            self.assertEqual(
                r["next"], (BASE + (60 if delta is None else delta + 1)) * 1000
            )
            self.assertIsNone(s.refresh(self.home))
            demo.replace(self.store, self.packet(n - 1, 42))
            self.assertIsNone(s.refresh(self.home))
        demo.replace(self.store, self.packet(7, 7))
        self.assertIsNone(s.refresh(self.home))
        self.assertEqual(s.a.pending(self.home), (BASE + 21) * 1000)
        st = s.a.state(self.home)
        self.assertEqual(st["policy"], self.grant)
        self.assertEqual((st["reads"], st["spent"]), (1, 0))

    def test_exact_binding_and_unknown_fields(self):
        p = self.packet()
        for bad in (
            {"product": True},
            {"format": "other"},
            {"origin": "https://different.invalid"},
            {"revision": False},
            {"revision": 2**63},
            {"sku": "lead-b"},
            {"sku": "LEAD-A"},
            {"saved_ms": self.now + 1},
            {"saved_ms": 0},
            {"start": BASE},
            {"start": BASE + 30 * 86400 + 1},
            {"start": 1.1},
            {"start": True},
            {"secret": None},
            {"price": 1},
            {"budget": 2},
            {"callback": "/"},
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                s.decode(s.c.compact(p | bad), self.grant, self.now)
        for raw in (
            b"{",
            b"[]",
            b" " * 1025,
            b"\xff",
            s.c.compact(p).replace(b'"start":', b'"start":2,"start":'),
        ):
            with self.assertRaises(ValueError):
                s.decode(raw, self.grant, self.now)

    def test_unsafe_files_are_ignored(self):
        self.begin()
        original = s.a.state(self.home)
        other = self.root / "other"
        self.path.rename(other)
        self.path.symlink_to(other)
        self.assertIsNone(s.refresh(self.home))
        self.path.unlink()
        os.link(other, self.path)
        self.assertIsNone(s.refresh(self.home))
        self.path.unlink()
        os.mkfifo(self.path, 0o600)
        self.assertIsNone(s.refresh(self.home))
        self.path.unlink()
        demo.replace(self.store, self.packet(2, 30))
        self.path.chmod(0o644)
        self.assertIsNone(s.refresh(self.home))
        self.store.rename(self.root / "old")
        self.store.mkdir(mode=0o700)
        demo.replace(self.store, self.packet(2, 30))
        self.assertIsNone(s.refresh(self.home))
        self.assertEqual(original, s.a.state(self.home))

    def test_same_time_newer_revision_and_old_timestamp(self):
        self.begin()
        demo.replace(self.store, self.packet(8, 10))
        self.assertEqual(s.refresh(self.home)["revision"], 8)
        demo.replace(self.store, self.packet(9, 30) | {"saved_ms": self.now - 1})
        self.assertIsNone(s.refresh(self.home))
        demo.replace(self.store, self.packet(8, 40))
        self.assertIsNone(s.refresh(self.home))
        self.assertEqual(s.a.pending(self.home), (BASE + 11) * 1000)
        self.now -= 1
        with self.assertRaises(ValueError):
            s.refresh(self.home)

    def test_recheck_respects_minimum_spacing(self):
        self.grant["interval"] = 30
        self.begin(with_schedule=False)
        demo.replace(self.store, self.packet(3, 9))
        self.assertEqual(s.refresh(self.home)["next"], (BASE + 30) * 1000)
        r = s.serve(self.home, lambda _: self.fail(), once=True)
        self.assertEqual(r["state"], "wait")

    def test_opt_out_and_stop(self):
        self.begin(0, False)
        demo.replace(self.store, self.packet())
        self.assertIsNone(s.refresh(self.home))
        self.assertEqual(s.a.pending(self.home), (BASE + 60) * 1000)
        self.assertEqual(s.a.stop(self.home)["hide"], [1])
        with self.assertRaises(ValueError):
            s.refresh(self.home)
        with self.assertRaises(ValueError):
            s.serve(self.home, lambda _: self.fail())

    def test_limits_and_no_unapproved_network(self):
        for m in (-1, True, "1", 65):
            with self.assertRaises(ValueError):
                s.begin(self.home, self.grant, self.store, m)
        for key in ("budget", "reads"):
            with self.assertRaises(ValueError):
                s.begin(self.home, self.grant | {key: 3}, self.store, 1)
        with self.assertRaises(ValueError):
            s.begin(self.store / "private", self.grant, self.store, 1)
        self.assertFalse(self.home.exists())
        self.begin(1)
        self.now = (BASE + 21) * 1000
        r = s.serve(
            self.home,
            lambda _: Local(offer(BASE + 21, BASE + 20, BASE + 30, unit=97501)),
        )
        self.assertEqual(
            (r["state"], r["reads"], r["spent"], r["alerts"]), ("above", 2, 0, [])
        )
        demo.replace(self.store, self.packet(2, 32))
        self.assertIsNone(s.refresh(self.home))
        self.assertEqual(s.serve(self.home, lambda _: self.fail())["state"], "done")
