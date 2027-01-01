"""Exercise durable local rechecks without a shop, browser or notification service."""

import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from itertools import pairwise, product
from pathlib import Path

from optional import lantern_latch_kit as kit
from tools import lantern_latch_continue as follow

KEY = {"series": "ShoeTrial", "item": 1, "sku": "LOC01"}
PRIVATE = {"code": "63122", "cap": 100000}
ENTRY = KEY | PRIVATE | {"seq": 1, "expected": 4}


def board(prices, *, first=None, **changes):
    """Build a compact table directly from strict suffix maxima, without advance."""
    end = len(prices)
    if first is None:
        first = max(1, end - 32)
    peaks = [
        [i, amount]
        for i, amount in enumerate(prices, 1)
        if i >= first and amount > max(prices[i:], default=0)
    ]
    return (
        KEY
        | {"seq": end, "first": first, "peaks": [["00000", "99999", peaks]]}
        | changes
    )


def encode(doc, html=False):
    if html:
        return follow.resume.page(doc)
    return json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()


def expected(status, seq, pending=None):
    return {"status": status, "seq": seq, "pending": pending, "may_display": False}


def job(start, origin, end, price):
    return {"since": start, "origin": origin, "through": end, "total": price}


class Follow(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "내 기기.db"

    def start(self, prices, mode="history"):
        data = PRIVATE | {"expected": len(prices), "mode": mode}
        return follow.handle(self.path, "init", data, encode(board(prices)))

    def sync(self, prices, html=False, **changes):
        packet = encode(board(prices, **changes), html)
        return follow.handle(self.path, "sync", {"expected": len(prices)}, packet)

    def ack(self, n):
        return follow.handle(self.path, "ack", {"through": n})

    def state(self):
        with closing(sqlite3.connect(self.path)) as db:
            [(state,)] = db.execute("SELECT state FROM device").fetchall()
        return json.loads(state)

    def test_dropped_packet_and_stale_ack_cannot_remove_fresher_work(self):
        path = [99000, 100001, 98000, 100000]
        self.assertEqual(self.start(path[:1]), expected("started", 1))
        self.assertEqual(
            self.sync(path, True), expected("advanced", 4, job(1, 3, 4, 100000))
        )
        path.append(97000)
        self.assertEqual(self.sync(path), expected("advanced", 5, job(1, 3, 5, 97000)))
        with self.assertRaises(ValueError):
            self.ack(4)
        self.assertEqual(
            self.sync(path, True), expected("duplicate", 5, job(1, 3, 5, 97000))
        )
        path.extend([104000, 98000])
        self.assertEqual(self.sync(path), expected("advanced", 7, job(5, 7, 7, 98000)))
        path.append(105000)
        self.assertEqual(self.sync(path), expected("advanced", 8))
        self.assertEqual(self.ack(8), expected("duplicate", 8))

    def test_forks_and_stale_packets_leave_pending_work_unchanged(self):
        path = [105000, 99000, 98000]
        self.start(path[:1])
        self.sync(path)
        saved = self.state()
        for doc, n in [
            (board(path[:2]), 2),
            (board(path), 4),
            (board(path), True),
            (board([105000, 99000, 97000]), 3),
            (board([105000, 99100, 98000, 96000]), 4),
            (board([105000, 98000, 98000, 96000]), 4),
            (board(path + [95000], series="Other"), 4),
            (board(path + [95000], sku="Other"), 4),
            (board(path + [95000], item=2), 4),
        ]:
            with self.subTest(doc=doc, n=n), self.assertRaises(ValueError):
                follow.handle(self.path, "sync", {"expected": n}, encode(doc))
            self.assertEqual(self.state(), saved)
        # An honest new high removes the older maxima it dominates.
        self.assertEqual(self.sync(path + [110000]), expected("advanced", 4))

    def test_full_window_then_gap_reanchors_without_reviving_a_pending_entry(self):
        path = [99000, 100001] + [98000] * 31
        self.start(path[:1])
        self.assertEqual(
            self.sync(path), expected("advanced", 33, job(1, 3, 33, 98000))
        )
        path.extend([100001] + [97000] * 32)
        self.assertEqual(self.sync(path), expected("gap", 66))
        self.assertEqual(self.sync(path), expected("duplicate", 66))
        path.extend([110000, 100000])
        self.assertEqual(
            self.sync(path, True), expected("advanced", 68, job(66, 68, 68, 100000))
        )

    def test_current_only_cannot_date_a_crossing_or_mix_encodings(self):
        self.start([110000], "current")
        with self.assertRaises(ValueError):
            self.sync([110000, 99000])
        self.assertEqual(
            self.sync([110000, 99000], first=2),
            expected("advanced", 2, job(1, None, 2, 99000)),
        )
        self.ack(2)
        self.assertEqual(
            self.sync([110000, 99000, 110000, 99000], first=4), expected("advanced", 4)
        )

    def test_retry_race_commits_one_advance_and_one_ack(self):
        path = [102000, 98000]
        self.start(path[:1])
        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(lambda n: self.sync(path, n % 2), range(12)))
            acks = list(pool.map(self.ack, [2] * 12))
        self.assertCountEqual(
            [r["status"] for r in results], ["advanced"] + ["duplicate"] * 11
        )
        self.assertTrue(all(r["pending"] == job(1, 2, 2, 98000) for r in results))
        self.assertCountEqual(
            acks, [expected("acked", 2)] + [expected("duplicate", 2)] * 11
        )
        self.assertEqual(self.sync(path), expected("duplicate", 2))

    def test_private_mode_and_withdrawal_even_if_pending(self):
        path = [110000, 97000]
        self.start(path[:1])
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.path.chmod(0o644)
        with self.assertRaises(ValueError):
            self.sync(path)
        self.path.chmod(0o600)
        self.sync(path)
        self.assertEqual(
            follow.handle(self.path, "withdraw", {}), expected("withdrawn", 2)
        )
        self.assertEqual(self.state(), {"seq": 2, "closed": True})
        self.assertEqual(self.sync(path + [99000]), expected("withdrawn", 2))
        self.assertEqual(self.ack(2), expected("withdrawn", 2))
        with self.assertRaises((ValueError, OSError)):
            self.start(path[:1])
        self.assertEqual(self.state(), {"seq": 2, "closed": True})

    def test_all_price_paths_check_latest_reentry_against_a_forward_scan(self):
        for path in product((99999, 100000, 100001), repeat=5):
            anchor = {
                "key": KEY,
                "mode": "history",
                "pending": None,
                **PRIVATE,
                **follow.observation(board(path[:1]), PRIVATE["code"], "history"),
            }
            origin = None
            for i, (a, b) in enumerate(pairwise(path), 2):
                if b > 100000:
                    origin = None
                elif a > 100000:
                    origin = i
            pending = None if origin is None else job(1, origin, len(path), path[-1])
            _, view = follow.step(
                anchor, "sync", {"expected": len(path)}, encode(board(path))
            )
            self.assertEqual(view, expected("advanced", len(path), pending), path)

    def test_kit_restart_replay_and_withdrawal_keep_settings_private(self):
        _, bundle = kit.build()
        root = self.path.parent
        (root / "OfferWatch-Latch.zip").write_bytes(bundle)
        watch = root / "watch.json"
        watch.write_bytes(encode(ENTRY))
        path = [99000, 100001, 98000, 100000]

        def run(*args, body=b"", bad=False):
            result = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    "OfferWatch-Latch.zip",
                    "follow",
                    args[0],
                    "device.db",
                    *map(str, args[1:]),
                ],
                input=body,
                cwd=root,
                capture_output=True,
                timeout=15,
                check=False,
            )
            self.assertEqual(result.returncode, 2 if bad else 0, result.stderr)
            for secret in (b"63122", b"ShoeTrial", b"LOC01", b"Traceback", b'"cap"'):
                self.assertNotIn(secret, result.stderr + result.stdout)
            if bad:
                self.assertEqual(result.stdout, b"")
                self.assertNotIn(b"100000", result.stderr)
                return None
            self.assertEqual(result.stderr, b"")
            return json.loads(result.stdout)

        run(
            "init", "watch.json", 1, body=encode(board(path[:1], sku="Other")), bad=True
        )
        self.assertFalse((root / "device.db").exists())
        self.assertEqual(
            run("init", "watch.json", 1, body=encode(board(path[:1]))),
            expected("started", 1),
        )
        packet = encode(board(path))
        run("sync", 5, body=packet, bad=True)
        run("sync", 4, body=packet + b"\n", bad=True)
        pending = job(1, 3, 4, 100000)
        self.assertEqual(run("sync", 4, body=packet), expected("advanced", 4, pending))
        self.assertEqual(
            run("sync", 4, body=encode(board(path), True)),
            expected("duplicate", 4, pending),
        )
        self.assertEqual(run("ack", 4), expected("acked", 4))
        self.assertEqual(run("sync", 4, body=packet), expected("duplicate", 4))
        self.assertEqual(run("withdraw"), expected("withdrawn", 4))
        self.assertEqual(run("sync", 4, body=packet), expected("withdrawn", 4))
        self.assertEqual(watch.read_bytes(), encode(ENTRY))
