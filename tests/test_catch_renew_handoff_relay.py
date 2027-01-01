import json
import sqlite3
import stat
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from itertools import combinations
from pathlib import Path
from threading import Barrier

from tools import offerwatch_renew_handoff_relay as relay


def packet(seq, arm="queue", **changes):
    def price(n):
        return [n, 1000 * n, 105000 if n % 2 else 100000, 1]

    return {
        "arm": arm,
        "record": price(seq),
        "prior": price(seq - 1) if seq > 1 else None,
        "received": 1000 * seq + 25,
        "end": 1000 * seq + 4000,
        "http": 204,
        "size": 2410,
        "sale_to": 1000 * seq + 4000,
    } | changes


class LocalRelay(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.path = Path(home.name).resolve() / "일시 보관 ?#%.db"

    def test_commit_survives_lost_forward_in_another_process(self):
        module = Path(relay.__file__).resolve().parent
        start = """
import json, os, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from offerwatch_renew_handoff_relay import append, latest
db = Path(sys.argv[2])
"""
        writer = (
            start
            + """
if not append(db, json.loads(sys.argv[3])):
    raise ValueError('Not a new observation')
os._exit(43)
"""
        )
        reader = start + 'print(json.dumps(latest(db, ("queue", "both"))))'
        cmd = [sys.executable, "-I", "-B", "-S", "-c"]
        notice = packet(2)
        lost = subprocess.run(
            [*cmd, writer, module, self.path, json.dumps(notice)],
            timeout=10,
            check=False,
        )
        self.assertEqual(lost.returncode, 43)
        result = subprocess.check_output([*cmd, reader, module, self.path], timeout=10)
        self.assertEqual(json.loads(result), notice)
        self.assertFalse(relay.append(self.path, notice))

    def test_missing_read_and_retry_preserves_first_copy(self):
        self.assertIsNone(relay.latest(self.path, ("queue",)))
        self.assertFalse(self.path.exists())
        first = packet(1, sale_to=0)
        self.assertTrue(relay.append(self.path, first))
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        self.assertFalse(
            relay.append(self.path, first | {"size": 2415, "received": 1770})
        )
        self.assertEqual(relay.latest(self.path, ("queue",)), first)

    def test_subsets_reordering_and_ties(self):
        rows = [
            packet(9, "direct", received=20100),
            packet(6, "ledger", received=6170),
            packet(6, "both", received=6070),
            packet(6, "queue", received=6070),
            packet(1, "direct", received=20200),
            packet(2, "queue", received=30100),
        ]
        for item in rows:
            self.assertTrue(relay.append(self.path, item))
        for count in range(1, len(relay.ARMS) + 1):
            for arms in combinations(relay.ARMS, count):
                candidates = [p for p in rows if p["arm"] in arms]
                expected = min(
                    candidates, key=lambda p: (-p["record"][0], p["received"])
                )
                self.assertEqual(relay.latest(self.path, arms), expected)
        self.assertEqual(relay.latest(self.path, ("both", "queue")), rows[2])

    def test_no_cross_route_delivery_or_silent_fallback_to_an_older_price(self):
        relay.append(self.path, packet(3, "direct"))
        self.assertIsNone(relay.latest(self.path, ("queue", "ledger")))
        old = packet(1, end=11000, sale_to=11000)
        expired = packet(4, end=4400, sale_to=4400, received=4500)
        relay.append(self.path, old)
        relay.append(self.path, expired)
        self.assertEqual(relay.latest(self.path, ("queue",)), expired)

    def test_conflicting_same_revision_or_previous_proof(self):
        observed = packet(5)
        relay.append(self.path, observed)
        for arm in relay.ARMS:
            for changes in (
                {"end": 9111},
                {"sale_to": 9111},
                {"record": [5, 5000, 104999, 1]},
                {"prior": [4, 4001, 100000, 1]},
            ):
                with (
                    self.subTest(arm=arm, changes=changes),
                    self.assertRaises(ValueError),
                ):
                    relay.append(self.path, packet(5, arm, **changes))
        self.assertEqual(relay.latest(self.path, relay.ARMS), observed)
        self.assertIsNone(relay.latest(self.path, ("direct",)))

    def test_chronology_preserved_across_gaps(self):
        relay.append(self.path, packet(6))
        for other in (
            packet(2, record=[2, 5001, 100000, 1], received=5011),
            packet(9, prior=[8, 5600, 100000, 1]),
            packet(5, record=[5, 5000, 99999, 1]),
            packet(7, prior=[6, 6000, 100001, 1]),
        ):
            with self.assertRaises(ValueError):
                relay.append(self.path, other)
        for n in (1, 2, 5, 7, 9):
            self.assertTrue(relay.append(self.path, packet(n)))

    def test_validation_happens_before_creation(self):
        for change in (
            {"arm": "unknown"},
            {"extra": 1},
            {"http": 503},
            {"http": 204.0},
            {"record": [2, 2000, True, 1]},
            {"prior": None},
            {"size": 0},
            {"prior": [1, 2000, 100000, 1]},
            {"prior": [5, 1000, 100000, 1]},
            {"received": 1999},
            {"end": 2000},
            {"sale_to": -1},
            {"record": [2, 2000, 100000, 0]},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                relay.append(self.path, packet(2) | change)
        for arms in ((), ("other",), ("both", "both"), ["both"], "queue"):
            with self.assertRaises(ValueError):
                relay.latest(self.path, arms)
        self.assertFalse(self.path.exists())

    def test_rollback_on_failed_insert(self):
        previous = packet(1)
        relay.append(self.path, previous)
        with closing(sqlite3.connect(self.path)) as db:
            db.execute(
                "CREATE TRIGGER stop BEFORE INSERT ON arrivals BEGIN SELECT RAISE(ABORT, 'stopped'); END"
            )
        with self.assertRaises(sqlite3.IntegrityError):
            relay.append(self.path, packet(3))
        self.assertEqual(relay.latest(self.path, relay.ARMS), previous)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT seq FROM prices").fetchall(), [(1,)])

    def test_concurrent_first_insert(self):
        barrier = Barrier(8)

        def submit(i):
            barrier.wait(timeout=10)
            return relay.append(self.path, packet(2, size=2450 + i))

        with ThreadPoolExecutor(max_workers=8) as group:
            accepted = list(group.map(submit, range(8)))
        self.assertEqual(sum(accepted), 1)
        self.assertEqual(
            relay.latest(self.path, ("queue",)),
            packet(2, size=2450 + accepted.index(True)),
        )

    def test_private_directory_and_regular_single_file_only(self):
        public = self.path.parent / "open"
        public.mkdir()
        public.chmod(0o755)
        with self.assertRaises(ValueError):
            relay.append(public / "offer.db", packet(1))
        relay.append(self.path, packet(1))
        self.path.chmod(0o644)
        with self.assertRaises(ValueError):
            relay.latest(self.path, relay.ARMS)
        self.path.chmod(0o600)
        alias = self.path.with_name("alias")
        alias.symlink_to(self.path)
        with self.assertRaises(ValueError):
            relay.append(alias, packet(2))
        self.path.with_name("alias2").hardlink_to(self.path)
        with self.assertRaises(ValueError):
            relay.latest(self.path, relay.ARMS)
