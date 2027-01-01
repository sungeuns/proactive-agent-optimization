"""Exercise the public quote channel independently of private watch state."""

import contextvars
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier, Event
from unittest.mock import patch

from tools import offerwatch_renew_freshgroup as fg
from tools import offerwatch_renew_freshgroup_audit as log

MARKET = fg.Market(
    "shop", "04524", "edition-A", tuple(f"Q{i}" for i in range(64)), 8000
)
START = fg.Quote(MARKET, 1, 100, tuple(99000 + i * 13 for i in range(64)))
NOW = fg.Quote(MARKET, 2, 4000, (100001,) + START.totals[1:-1] + (None,))


class Quotes(unittest.TestCase):
    def test_roundtrip(self):
        for n in range(1, 65):
            m = replace(MARKET, codes=MARKET.codes[:n])
            a = replace(START, market=m, totals=START.totals[:n])
            b = replace(NOW, market=m, totals=NOW.totals[:n])
            self.assertEqual(fg.receive(m, fg.payload(a), now=100), a)
            for choose in (True, False):
                data = fg.payload(b, a, compact=choose)
                self.assertLessEqual(len(data), len(fg.payload(b, a, compact=False)))
                self.assertEqual(fg.receive(m, data, a, now=4000), b)

    def test_prices_and_eligibility(self):
        body = fg.payload(NOW, START)
        self.assertEqual(fg.unpack(body)[3], "edit")
        q = fg.receive(MARKET, body, START, now=6999)
        self.assertEqual((q.totals[0], q.totals[63]), (100001, None))
        self.assertEqual(START.totals[0], 99000)

    def test_duplicate_or_missing_edit(self):
        msg = fg.unpack(fg.payload(NOW, START))
        pair = msg[5]
        for bad in [
            [],
            None,
            [pair[0]],
            pair[::-1],
            pair + pair,
            [[True, 1]],
            [[0, False]],
            [[64, None]],
            [[0, 1, 1]],
            [0],
        ]:
            with self.assertRaises(ValueError):
                fg.receive(MARKET, fg.pack([*msg[:5], bad, msg[6]]), START, now=4000)

    def test_altered_unchanged_value(self):
        old = replace(START, totals=START.totals[:1] + (91,) + START.totals[2:])
        with self.assertRaises(ValueError):
            fg.receive(MARKET, fg.payload(NOW, START), old, now=4000)

    def test_wrong_base_and_new_device(self):
        for compact in (True, False):
            with self.assertRaises(ValueError):
                fg.receive(MARKET, fg.payload(NOW, START, compact=compact), now=4000)
        with self.assertRaises(ValueError):
            fg.receive(
                MARKET, fg.payload(NOW, START), replace(START, revision=2), now=4000
            )
        with self.assertRaises(ValueError):
            fg.receive(MARKET, fg.payload(START), START, now=100)

    def test_boundaries(self):
        for now in [0, True, 3999, 7000, 7001, 8000, 4000.0]:
            with self.assertRaises(ValueError):
                fg.receive(MARKET, fg.payload(NOW), now=now)
        later = replace(NOW, at=7900)
        with self.assertRaises(ValueError):
            fg.receive(MARKET, fg.payload(later), now=8000)

    def test_cross_scope(self):
        for changed in [
            {"shop": "other"},
            {"zone": "63122"},
            {"block": "Q"},
            {"until": 8010},
            {"codes": MARKET.codes[::-1]},
        ]:
            other = replace(MARKET, **changed)
            with self.assertRaises(ValueError):
                fg.receive(other, fg.payload(NOW), now=4000)
            with self.assertRaises(ValueError):
                fg.payload(NOW, replace(START, market=other))

    def test_oversize_and_trailing(self):
        body = fg.payload(NOW)
        for bad in (
            body + body,
            body[:-1],
            fg.pack(["X" * 18000]),
            b"\xff",
            None,
            fg.pack({}),
            b" " * 17000,
        ):
            with self.assertRaises(ValueError):
                fg.receive(MARKET, bad, now=4000)

    def test_unsafe_market(self):
        for changed in [
            {"shop": "user\n"},
            {"zone": "개인"},
            {"until": True},
            {"block": ""},
            {"codes": ("T", "t")},
            {"codes": ()},
            {"codes": ["K"]},
            {"codes": MARKET.codes + ("K",)},
        ]:
            with self.assertRaises(ValueError):
                replace(MARKET, **changed)

    def test_bad_price_or_type(self):
        for bad in (False, 0, -1, 1.2, "123", 3000000001):
            with self.assertRaises(ValueError):
                replace(NOW, totals=(bad,) + NOW.totals[1:])
        with self.assertRaises(ValueError):
            replace(START, totals=list(START.totals))

    def test_rollback(self):
        for q in [replace(NOW, revision=1), replace(NOW, at=99)]:
            with self.assertRaises(ValueError):
                fg.payload(q, START)
        with self.assertRaises(ValueError):
            fg.payload(START, NOW)

    def test_same_version_renewal(self):
        current = replace(START, at=4010)
        self.assertEqual(
            fg.receive(MARKET, fg.payload(current, START), START, now=4020), current
        )
        self.assertEqual(current.tag(), START.tag())


class Sharing(unittest.TestCase):
    def test_owner_context(self):
        account = contextvars.ContextVar("user", default=None)
        token = account.set("client")
        try:

            def read(m):
                self.assertIsNone(account.get())
                account.set("inner")
                return NOW

            g = fg.Group(MARKET, read, now=lambda: 4000)
            self.assertEqual(g.fetch()[1], NOW)
            self.assertEqual(account.get(), "client")
        finally:
            account.reset(token)

    def test_no_retention(self):
        calls = []
        g = fg.Group(MARKET, lambda m: calls.append(m) or NOW, now=lambda: 4000)
        for _ in range(3):
            generation, new = g.fetch()
            self.assertTrue(g.current(generation, new))
        self.assertEqual(calls, [MARKET] * 3)
        g.invalidate()
        self.assertFalse(g.current(generation, new))

    def test_invalidation_during_read(self):
        got = Event()
        release = Event()

        def source(m):
            if not got.is_set():
                got.set()
                release.wait(3)
            return NOW

        g = fg.Group(MARKET, source, now=lambda: 4000)
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(g.fetch)
            self.assertTrue(got.wait(2))
            g.invalidate()
            self.assertEqual(g.fetch(), (1, NOW))
            release.set()
            with self.assertRaises(ValueError):
                first.result(timeout=3)
            self.assertFalse(g.current(0, NOW))

    def test_partitions_and_flight(self):
        for keyed in (True, False):
            self.concurrent(keyed, False)

    def test_failure_is_fanned_out_then_forgotten(self):
        self.concurrent(False, True)

    def concurrent(self, keyed, fail):
        barrier = Barrier(4, timeout=5)
        calls = []

        class Waiting(fg.Future):
            def result(self, timeout=None):
                barrier.wait()
                return super().result(timeout=timeout)

        def source(m):
            calls.append(m)
            barrier.wait()
            if fail:
                raise OSError("gone")
            return NOW

        g = fg.Group(MARKET, source, by_revision=keyed, now=lambda: 4000)
        with (
            patch.object(fg, "Future", Waiting),
            ThreadPoolExecutor(max_workers=4) as pool,
        ):
            tasks = [
                pool.submit(g.fetch, replace(START, revision=i % 2 + 1))
                for i in range(4)
            ]
            for task in tasks:
                if fail:
                    with self.assertRaises(OSError):
                        task.result(timeout=7)
                else:
                    self.assertEqual(task.result(timeout=7), (0, NOW))
        self.assertEqual(len(calls), 2 if keyed else 1)
        barrier = Barrier(1)
        fail = False
        self.assertEqual(g.fetch(), (0, NOW))
        self.assertEqual(len(calls), 3 if keyed else 2)

    def test_follower_deadline(self):
        started = Event()
        release = Event()

        def load(m):
            started.set()
            release.wait(3)
            return NOW

        g = fg.Group(MARKET, load, now=lambda: 4000)
        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(g.fetch)
            self.assertTrue(started.wait(2))
            try:
                with self.assertRaises(TimeoutError):
                    g.fetch(deadline=4001)
            finally:
                release.set()
            self.assertEqual(pending.result(timeout=2), (0, NOW))

    def test_scope_and_deadline(self):
        for bad in (None, START, replace(NOW, market=replace(MARKET, zone="63122"))):
            g = fg.Group(MARKET, lambda m, q=bad: q, now=lambda: 4000)
            with self.assertRaises(ValueError):
                g.fetch()
        g = fg.Group(MARKET, lambda m: NOW, now=lambda: 4000)
        with self.assertRaises(ValueError):
            g.fetch(deadline=4000)
        with self.assertRaises(ValueError):
            g.fetch(replace(START, market=replace(MARKET, zone="63122")))


class Logs(unittest.TestCase):
    def raw(self, *rows):
        return ("\n".join([log.HEADER, *rows]) + "\n").encode()

    def test_disjoint_and_expiry(self):
        sample = self.raw(
            "0,A,1,0,100,500,40,100",
            "10,A,1,1,100,490,41,100",
            "20,B,1,0,50,510,42,51",
            "100,A,1,0,100,495,44,90",
        )
        result = log.analyze(sample, 50)
        whole = result["models"]["byGroup"]
        self.assertEqual(whole["reads"], 3)
        self.assertEqual(whole["inBudget"], 2)
        self.assertEqual(result["models"]["byBase"]["reads"], 4)
        self.assertEqual(whole["bothBytes"], 1722)
        self.assertEqual(result["maxExtraBytesForTie"], 490)

    def test_change_during_wait(self):
        result = log.analyze(
            self.raw(
                "0,A,1,0,40,100,20,50", "1,A,1,0,10,100,20,50", "40,A,2,1,30,100,20,50"
            )
        )["models"]
        self.assertEqual(result["alone"]["changedDuringRead"], 1)
        self.assertEqual(result["byGroup"]["changedDuringRead"], 2)
        self.assertEqual(result["byGroup"]["currentInBudget"], 1)

    def test_parse_failures(self):
        row = "1,K,2,1,10,20,30,40"
        for bad in [
            "",
            "2,B,1,0,-1,1,1,1",
            row + ",private",
            row.replace("K", "a@b"),
            row.replace(",2,", ",0,"),
            "0,K,1,0,1,1,1,1",
            "2,K,1,0,1,1,1,1",
            "2,K,2,3,1,1,1,1",
        ]:
            with self.assertRaises(ValueError):
                log.analyze(self.raw(row, bad))
        for overhead in (True, -1, "1", 10**15):
            with self.assertRaises(ValueError):
                log.analyze(self.raw(row), overhead)
