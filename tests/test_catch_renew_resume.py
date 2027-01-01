"""Verify compact history, missed updates, crashes, races and the portable bundle."""

import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from itertools import product
from pathlib import Path

from optional import catch_renew_resume_kit as kit
from tools import offerwatch_renew_resume as f
from tools import offerwatch_renew_resume_device as device


def csv(i, level):
    return f.u.render(
        ("demo", "04524", i, {"A": [100 + level, 10, 0, 1, int(level == 0)]})
    )


def direct(levels, joined, cap, policy):
    if not levels[-1] or levels[-1] > cap:
        return None
    last = None
    for rev, value in enumerate(levels[joined - 1 : -1], joined):
        if value == 0 and policy == "continuous":
            last = None
        if value > cap:
            last = rev
    return last


class Prices(unittest.TestCase):
    def test_exhaustive(self):
        count = 0

        def walk(prefix, levels):
            nonlocal count
            i = len(levels) + 1
            for x in range(4):
                packet = f.publish(prefix, csv(i, x), i, i + 1)
                here = levels + [x]
                if i < 6:
                    walk(packet, here)
                    continue
                board = f.decode(packet)
                for j, cap, mode in product(range(1, 6), range(1, 4), f.MODES):
                    if not here[j - 1]:
                        continue
                    self.assertEqual(
                        f.witness(board, "A", j, 110 + cap, mode),
                        direct(here, j, cap, mode),
                    )
                    count += 1

        walk(None, [])
        self.assertEqual(count, 92160)

    def test_consecutive(self):
        a = f.publish(None, csv(1, 1), 1, 2)
        for raw, at in (
            (csv(3, 1), 2),
            (csv(1, 1), 2),
            (csv(2, 2), 1),
            (csv(2, 2).replace(b"demo", b"other"), 2),
            (csv(2, 2).replace(b",A,", b",B,"), 2),
        ):
            with self.assertRaises(ValueError):
                f.publish(a, raw, at, 5)

    def test_expiry(self):
        raw = f.publish(None, csv(3, 1), 5, 9)
        h = f.marker(raw)
        self.assertEqual(f.fresh(raw, h, 5)["revision"], 3)
        for now in (4, 9, False, 8.0):
            with self.assertRaises(ValueError):
                f.fresh(raw, h, now)
        with self.assertRaises(ValueError):
            f.fresh(raw, h.replace(b'"issued":5', b'"issued":5.0'), 6)

    def test_invalid_packet(self):
        raw = f.publish(None, csv(6, 1), 1000, 2000)
        for add in (
            {"highs": {"A": [[5, 120]]}},
            {"breaks": {"B": 6}},
            {"breaks": {"A": 6}},
            {"extra": 1},
            {"issued": False},
        ):
            with self.assertRaises(ValueError):
                f.decode(f.u.pack({**f.decode(raw), **add}))
        for value in (raw[:-1], b'{"first":6,' + raw[1:], b" " * 2097153):
            with self.assertRaises(ValueError):
                f.decode(value)

    def test_repeated_prices(self):
        packet = None
        for i in range(1, 121):
            packet = f.publish(packet, csv(i, 2 if i < 120 else 1), i, i + 2)
        self.assertEqual(f.decode(packet)["highs"], {"A": [[119, 112]]})

    def test_csv(self):
        raw = kit.sample()
        self.assertTrue(f.compare(raw, 1, 100000)["skip"])
        for bad in (
            raw.replace(b"r3", b"r4"),
            raw.replace(b"OW-A", b"OW-B", 1),
            raw.replace(b"04524", b"12345", 1),
            raw.replace(b"95000", b"95e3", 1),
        ):
            with self.assertRaises(ValueError):
                f.compare(bad, 1, 100000)
        for join in (True, 3, 6, 7):
            with self.assertRaises(ValueError):
                f.compare(raw, join, 100000)


class Ledger(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db = Path(temp.name) / "store"
        self.packets = []
        p = None
        for i, value in enumerate([1, 3, 0, 1, 2, 1], 1):
            p = f.publish(p, csv(i, value), i * 10, 99)
            self.packets.append(p)
        self.prefs = [{"sku": "A", "mode": "continuous", "cap": 111}]

    def apply(self, op, r=1, **kwargs):
        raw = self.packets[r - 1]
        return device.apply(
            self.db, op, packet=raw, head=f.marker(raw), now=r * 10, **kwargs
        )

    def join(self):
        return self.apply("join", prefs=self.prefs, consent=True)

    def test_consent(self):
        with self.assertRaises(ValueError):
            self.apply("join", prefs=self.prefs)
        self.assertFalse(self.db.exists())
        self.join()
        with self.assertRaises(ValueError):
            self.join()

    def test_rollback(self):
        self.join()
        self.assertEqual(self.apply("check", 4), {"items": []})
        self.assertEqual(self.apply("check", 6)["items"][0]["witness"], 5)
        p = self.packets[4]
        with self.assertRaises(ValueError):
            device.apply(self.db, "check", packet=p, head=f.marker(p), now=62)
        p = f.publish(self.packets[4], csv(6, 3), 60, 99)
        with self.assertRaises(ValueError):
            device.apply(self.db, "check", packet=p, head=f.marker(p), now=62)

    def test_revoke(self):
        self.join()
        self.assertTrue(device.apply(self.db, "revoke", sku="A", now=21)["revoked"])
        self.assertEqual(self.apply("check", 6)["items"], [])

    def test_accept_once(self):
        self.join()

        def finish(level):
            return self.apply("accept", 6, sku="A", quote=csv(6, level))["accepted"]

        self.assertIsNone(finish(2))
        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(finish, [1] * 12))
        self.assertEqual(sum(bool(v) for v in results), 1)
        self.assertEqual(self.apply("check", 6)["items"], [])

    def test_killed_before_commit(self):
        self.join()
        src = """import os,sqlite3,sys
from tools import offerwatch_renew_resume_device as d
class Stop(sqlite3.Connection):
 def execute(self,sql,*a):
  result=super().execute(sql,*a)
  if sql.startswith("INSERT OR REPLACE"):
   os._exit(71)
  return result
connect=sqlite3.connect
sqlite3.connect=lambda *a,**kw:connect(*a,**kw,factory=Stop)
packet=sys.stdin.buffer.read()
d.apply(sys.argv[1],"accept",packet=packet,head=d.feed.marker(packet),now=60,quote=d.u.render(("demo","04524",6,{"A":[101,10,0,1,0]})),sku="A")
"""
        job = subprocess.run(
            [sys.executable, "-B", "-S", "-c", src, str(self.db)],
            input=self.packets[5],
            cwd=kit.ROOT,
            capture_output=True,
            check=False,
            timeout=15,
        )
        self.assertEqual(job.returncode, 71, job.stderr)
        self.assertEqual(
            self.apply("accept", 6, sku="A", quote=csv(6, 1))["accepted"]["sku"], "A"
        )
        self.assertEqual(self.apply("check", 6)["items"], [])

    def test_portable_demo(self):
        with zipfile.ZipFile(BytesIO(kit.bundle())) as z:
            z.extractall(self.db)
        result = subprocess.check_output(
            [sys.executable, "-I", "-B", "-S", self.db / "demo.py"], timeout=32
        )
        data = json.loads(result)
        self.assertEqual(data["continuous"], ["OW-A"])
        self.assertEqual(data["skip"], ["OW-A", "OW-C"])
        self.assertEqual(data["sent"], 0)
