"""Compare small mixed portfolios with independent, private Trail databases."""

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from tools import lantern_latch_pulse_gap_window_overlap_batch as b
from tools import lantern_latch_pulse_gap_window_overlap_watch as w

ROOT = Path(__file__).resolve().parents[1]
BOOK = [99, 120, 99, 101, 99, 98, 105, 100, 98, 98]
PEN = [99, 110, 103, 104, 98, 98, 98, 98, 98, 98]
USER = {"series": "Coast", "sku": "BOOK", "cap": 100, "stop": 20000}


def packet(n, start=0, pen=PEN):
    """Keep the suffix records by exhaustive comparison in the original ledger."""
    times = [100 * (i + 1) for i in range(start, n)]
    rows = []
    for sku, prices in (("BOOK", BOOK), ("PEN", pen)):
        if prices is None:
            continue
        values = prices[start:n]
        points = [
            [i, v] for i, v in enumerate(values) if all(x < v for x in values[i + 1 :])
        ]
        rows.append([sku, points])
    return w.encode(["OfferWatch-Trail-1", "Coast", times, rows])


class Batch(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.path = self.root / "portfolio.db"
        self.tags = []

    def compare(self, op, now=None, at=None, raw=None, *, users=None, keys=None):
        got = b.handle(self.path, op, now=now, at=at, raw=raw, users=users, keys=keys)
        if users is not None:
            self.tags.extend(users)
        selected = (
            users if users is not None else keys if keys is not None else self.tags
        )
        want = {
            name: w.handle(
                self.root / (name + ".db"),
                "init" if users else op,
                now=now,
                at=at,
                raw=raw,
                user=users[name] if users else None,
            )
            for name in selected
        }
        self.assertEqual(w.encode(got), w.encode(want))
        return got

    def initial(self, users=None):
        self.compare(
            "init",
            200,
            200,
            packet(2),
            users=users or {"a": USER, "p": USER | {"sku": "PEN"}},
        )

    def test_invalid_registration_never_publishes_a_database(self):
        for users in (
            {},
            {"a": USER, "": USER},
            {"a": USER, "invalid/id": USER},
            {"a": USER, "wrong": USER | {"series": "Elsewhere"}},
            {"a": USER, "extra": USER | {"sent": True}},
            {"a": USER, "expired": USER | {"stop": 200}},
            {"a": USER, "wrong": USER | {"sku": "book"}},
            {"a": USER, "wrong": USER | {"cap": 100.0}},
        ):
            with self.subTest(users=users):
                with self.assertRaises(ValueError):
                    b.handle(
                        self.path, "init", now=200, at=200, raw=packet(2), users=users
                    )
                self.assertFalse(self.path.exists())
        self.initial()

    def test_cli_duplicate_config_keys_and_extra_selection(self):
        config = self.root / "private.json"
        raw = w.encode(USER)
        for invalid in (
            b'{"a":' + raw + b',"a":' + raw + b"}",
            b'{"a":' + raw.replace(b'"cap":100', b'"cap":101,"cap":100') + b"}",
        ):
            config.write_bytes(invalid)
            with self.assertRaises(ValueError):
                b.main(["init", str(self.path), str(config), "200", "200"])
            self.assertFalse(self.path.exists())
        config.write_bytes(w.encode({"book": USER, "pen": USER | {"sku": "PEN"}}))
        self.assertEqual(
            b.settings(config), {"book": USER, "pen": USER | {"sku": "PEN"}}
        )
        self.initial()
        self.compare("sync", 300, 300, packet(3))
        with self.assertRaises(ValueError):
            b.main(["take", str(self.path), "300", "300", "a", "a"])
        self.assertEqual(
            b.main(["take", str(self.path), "300", "300", "a"]),
            {"a": w.view("review", observed=300, over_at=200, total=99)},
        )
        self.assertEqual(
            b.main(["withdraw", str(self.path), "p"]), {"p": w.view("withdrawn")}
        )

    def test_each_public_read_decodes_exactly_once(self):
        users = {f"w{i}": USER | {"cap": 100 + i} for i in range(100)}
        with patch.object(w.merchant, "parse", wraps=w.merchant.parse) as parse:
            b.handle(self.path, "init", now=200, at=200, raw=packet(2), users=users)
            self.assertEqual(parse.call_count, 1)
            for calls in (2, 3):
                out = b.handle(self.path, "sync", now=300, at=300, raw=packet(3))
                self.assertEqual(parse.call_count, calls)
                self.assertEqual(sum(r["pending"] for r in out.values()), 20)
            reviews = b.handle(self.path, "take", now=300, at=300)
            self.assertEqual(parse.call_count, 3)
            self.assertEqual(sum(r["status"] == "review" for r in reviews.values()), 20)

    def test_replacement_preservation_cancellation_and_joins(self):
        self.initial(
            {
                "ordinary": USER,
                "higher": USER | {"cap": 102},
                "pen": USER | {"sku": "PEN"},
                "exact": USER | {"cap": 120},
                "gone": USER,
                "short": USER | {"stop": 300},
            }
        )
        first = self.compare("sync", 300, 300, packet(3))
        self.assertTrue(first["ordinary"]["pending"])
        self.assertFalse(first["exact"]["pending"])
        self.assertEqual(first["short"]["status"], "expired")
        self.compare("withdraw", keys=["gone"])
        self.compare("sync", 301, 300, packet(3))
        self.compare(
            "join",
            301,
            300,
            packet(3),
            users={"new": USER, "later": USER | {"cap": 102}},
        )
        advanced = self.compare("sync", 501, 500, packet(5, 1))
        self.assertFalse(advanced["later"]["pending"])
        self.assertEqual(advanced["gone"]["status"], "withdrawn")
        got = self.compare("take", 501, 500, keys=["higher", "new", "ordinary"])
        self.assertEqual(
            [got[k]["over_at"] for k in ("higher", "new", "ordinary")], [200, 400, 400]
        )
        self.compare("sync", 502, 500, packet(5, 1))
        self.compare("sync", 600, 600, packet(6, 2))
        pen = self.compare("take", 600, 600)
        self.assertEqual(pen["pen"]["over_at"], 400)
        self.assertEqual(pen["ordinary"]["status"], "empty")
        self.compare("sync", 700, 700, packet(7, 2))
        self.compare("sync", 800, 800, packet(8, 2))
        self.assertEqual(self.compare("take", 800, 800)["ordinary"]["over_at"], 700)

    def test_pending_cancellation_and_gap_close(self):
        self.initial()
        self.compare("sync", 300, 300, packet(3))
        self.compare("sync", 700, 700, packet(7))
        out = self.compare("take", 700, 700, keys=["a"])
        self.assertEqual(out["a"]["status"], "empty")
        self.compare("sync", 800, 800, packet(8))
        gap = self.compare("sync", 1000, 1000, packet(10, 8))
        self.assertEqual({v["status"] for v in gap.values()}, {"gap"})
        self.assertEqual(self.compare("take", 1000, 1000)["p"]["status"], "gap")

    def test_start_clock_and_inclusive_three_hour_cutoff(self):
        self.initial({"edge": USER, "old": USER})
        self.compare("join", 201, 200, packet(2), users={"late": USER})
        limit = 200 + w.AGE
        pending = self.compare("sync", limit, 300, packet(3))
        self.assertFalse(pending["late"]["pending"])
        self.assertEqual(
            self.compare("take", limit, 300, keys=["edge"])["edge"]["over_at"], 200
        )
        replay = self.compare("sync", limit + 1, 300, packet(3))
        self.assertFalse(replay["old"]["pending"])
        self.assertEqual(self.compare("take", limit + 1, 300)["old"]["status"], "empty")

    def test_atomic_failed_sync_preserves_pending_clock_and_cursor(self):
        self.initial()
        self.compare("sync", 300, 300, packet(3))
        changed = [99, 109, *PEN[2:]]
        for at, raw in (
            (500, packet(5, pen=None)),
            (500, packet(5, pen=changed)),
            (500, packet(5) + b" "),
            (500, packet(5).replace(b"Coast", b"Other")),
            (500, packet(5).replace(b"300", b"301")),
            (200, packet(2)),
            (400, packet(5)),
        ):
            with self.subTest(at=at, raw=raw), self.assertRaises(ValueError):
                b.handle(self.path, "sync", now=510, at=at, raw=raw)
        # The first row would have advanced on a partial write. It must still be consumable.
        self.assertEqual(self.compare("take", 301, 300)["a"]["over_at"], 200)
        self.compare("sync", 500, 500, packet(5))

    def test_full_packet_replay_and_independent_withdrawal(self):
        self.initial()
        self.compare("sync", 300, 300, packet(3))
        self.compare("withdraw", keys=["p"])
        with self.assertRaises(ValueError):
            b.handle(self.path, "sync", now=301, at=300, raw=packet(3, pen=None))
        self.compare("sync", 301, 300, packet(3))
        self.compare("sync", 500, 500, packet(5, pen=None))
        self.assertEqual(self.compare("take", 501, 500)["p"]["status"], "withdrawn")

    def test_failed_commit_returns_no_receipt_and_loses_no_review(self):
        self.initial({"one": USER, "two": USER})
        self.compare("sync", 300, 300, packet(3))
        connect = sqlite3.connect
        failures = []

        def authorizer(action, name, *_):
            if action == sqlite3.SQLITE_TRANSACTION and name == "COMMIT":
                failures.append(name)
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        def fail_commit(*args, **kwargs):
            db = connect(*args, **kwargs)
            db.set_authorizer(authorizer)
            return db

        with (
            patch.object(sqlite3, "connect", fail_commit),
            self.assertRaises((sqlite3.Error, ValueError)),
        ):
            b.handle(self.path, "take", now=302, at=300)
        self.assertEqual(failures, ["COMMIT"])
        got = self.compare("take", 301, 300)
        self.assertEqual([v["status"] for v in got.values()], ["review", "review"])
        self.compare("take", 302, 300)

    def test_membership_and_selected_calls_are_atomic(self):
        self.initial()
        self.compare("sync", 300, 300, packet(3))
        for op in ("take", "withdraw"):
            for keys in (["a", "a"], ["a", "unknown"], [], ["a", False], "a"):
                options = {"now": 301, "at": 300} if op == "take" else {}
                with self.subTest(op=op, keys=keys), self.assertRaises(ValueError):
                    b.handle(self.path, op, keys=keys, **options)
        with self.assertRaises(ValueError):
            b.handle(self.path, "withdraw")
        self.compare("withdraw", keys=["p"])
        for users in (
            {"new": USER, "p": USER},
            {"new": USER, "a": USER},
            {"new": USER, "bad": USER | {"cap": True}},
            {"new": USER, "bad": USER | {"sku": "NONE"}},
            {"": USER},
        ):
            with self.subTest(users=users), self.assertRaises(ValueError):
                b.handle(self.path, "join", now=301, at=300, raw=packet(3), users=users)
        for now, at, raw in (
            (299, 200, packet(2)),
            (301, 300, packet(3, pen=None)),
            (500, 500, packet(5)),
        ):
            with self.subTest(now=now), self.assertRaises(ValueError):
                b.handle(
                    self.path, "join", now=now, at=at, raw=raw, users={"new": USER}
                )
        self.compare("join", 301, 300, packet(3), users={"new": USER})
        with self.assertRaises(ValueError):
            b.handle(self.path, "take", now=300, at=300, keys=["a"])
        self.assertEqual(self.compare("take", 302, 300)["a"]["over_at"], 200)

    def test_exclusive_private_database(self):
        self.initial()
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        with self.assertRaises((OSError, ValueError)):
            b.handle(
                self.path, "init", now=200, at=200, raw=packet(2), users={"a": USER}
            )
        alias = self.root / "alias"
        alias.symlink_to(self.path)
        with self.assertRaises((OSError, ValueError)):
            b.handle(alias, "withdraw", keys=["a"])
        self.path.chmod(0o644)
        with self.assertRaises((OSError, ValueError)):
            b.handle(self.path, "withdraw", keys=["a"])
        self.path.chmod(0o600)
        extra = self.root / "extra"
        os.link(self.path, extra)
        with self.assertRaises((OSError, ValueError)):
            b.handle(self.path, "withdraw", keys=["a"])
        extra.unlink()
        self.compare("sync", 300, 300, packet(3))

    def test_concurrent_processes_consume_once_per_portfolio(self):
        self.initial({"alpha": USER, "beta": USER | {"cap": 101}})
        self.compare("sync", 300, 300, packet(3))
        command = """import sys, json
from tools import lantern_latch_pulse_gap_window_overlap_batch as b
print(json.dumps(b.handle(sys.argv[1],"take",now=300,at=300)))
"""

        def take(_):
            raw = subprocess.check_output(
                [sys.executable, "-B", "-c", command, str(self.path)],
                cwd=ROOT,
                timeout=15,
            )
            data = json.loads(raw)
            return data["alpha"]["status"], data["beta"]["status"]

        with ThreadPoolExecutor(4) as pool:
            got = list(pool.map(take, range(8)))
        self.assertEqual(sorted(got), [("empty", "empty")] * 7 + [("review", "review")])
