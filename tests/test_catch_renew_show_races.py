"""Competing Pocket observers. These tests exercise the ledger, not a desktop."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from optional import catch_renew_show_races as lab
from tools import offerwatch_renew_pocket as watch
from tools import offerwatch_renew_show as show

START = 1798000000000
TICK = 602000
SHORT = {"status": "insufficient"}


def times(offset=0):
    return list(range(START + offset, START + offset + 1001, 100))


class Boundaries(unittest.TestCase):
    def setUp(self):
        home = self.enterContext(TemporaryDirectory())
        self.path = Path(home).resolve() / "private.db"
        self.utc = self.enterContext(patch.object(watch, "now", return_value=START))
        self.tick = self.enterContext(
            patch.object(show, "monotonic", return_value=TICK)
        )
        self.base = lab.seed(self.path)

    def clock(self, wall, steady=None):
        self.utc.return_value = START + wall
        self.tick.return_value = TICK + (wall if steady is None else steady)

    def test_minimum_ttl_is_exclusive_and_strict(self):
        for ttl in (None, True, 1000, 0, -1, 1001.0, "2000", 30001):
            with self.subTest(ttl=ttl), self.assertRaises(ValueError):
                show.claim(self.path, ttl)
        h = show.claim(self.path, 1001)
        self.assertEqual(h["lease_until"], START + 1001)
        self.clock(1000)
        self.assertEqual(show.finish(self.path, h, times()), lab.expected(h, times()))

    def test_quote_can_expire_earlier_than_lease(self):
        deadline = watch.inbox(self.path)["until"]
        h = show.claim(self.path, 30000)
        self.assertEqual(h["lease_until"], deadline)
        self.assertTrue(show.release(self.path, h))
        self.clock(deadline - START - 1000)
        self.assertEqual(show.claim(self.path), {"status": "late"})
        self.clock(deadline - START)
        self.assertEqual(show.claim(self.path), lab.EMPTY)
        self.assertEqual(show.receipt(self.path, h["event"]), lab.EMPTY)

    def test_both_clocks_must_reach_one_second(self):
        h = show.claim(self.path)
        for wall, steady in ((1000, 999), (999, 1000), (999, 999)):
            self.clock(wall, steady)
            self.assertEqual(show.finish(self.path, h, times()), SHORT)
        self.clock(1000)
        self.assertEqual(show.finish(self.path, h, times()), lab.expected(h, times()))

    def test_drift_and_clock_reversal_reject_live_handle(self):
        h = show.claim(self.path)
        for wall, steady in (
            (-1, 1),
            (1, -1),
            (1151, 1000),
            (1000, 1151),
            (2600, 2599),
            (2599, 2600),
        ):
            with self.subTest(wall=wall, steady=steady):
                self.clock(wall, steady)
                self.assertFalse(show.check(self.path, h))
                self.assertFalse(show.release(self.path, h))
                self.assertEqual(show.finish(self.path, h, times()), lab.STALE)
                self.assertEqual(show.receipt(self.path, h["event"]), lab.EMPTY)

    def test_second_clock_read_cannot_approve_future_or_expired_samples(self):
        h = show.claim(self.path)
        for wall, steady in ((999, 1000), (1000, 999), (2600, 2600)):
            self.utc.side_effect = [START + 1000, START + wall]
            self.tick.side_effect = [TICK + 1000, TICK + steady]
            self.assertEqual(show.finish(self.path, h, times()), lab.STALE)
            self.utc.side_effect = self.tick.side_effect = None
            self.assertEqual(show.receipt(self.path, h["event"]), lab.EMPTY)
            self.assertEqual(watch.inbox(self.path), h["message"])

    def test_invalid_noncontinuous_or_wrongly_typed_samples_are_not_proof(self):
        h = show.claim(self.path)
        self.clock(1100)
        x = times()
        invalid = (
            None,
            {},
            tuple(x),
            [],
            x[:-1],
            x[::-1],
            x[:3] + x[2:],
            x[:1] + x[2:],
            [True, *x[1:]],
            [float(x[0]), *x[1:]],
            [str(x[0]), *x[1:]],
            times(-1),
            times(101),
            [x[0], x[0] + 151, *x[2:]],
            [x[0]] * 30002,
        )
        for i, bad in enumerate(invalid):
            with self.subTest(case=i):
                self.assertEqual(show.finish(self.path, h, bad), SHORT)
                self.assertTrue(show.check(self.path, h))
        edge = [x[0], x[0] + 150, *x[2:]]
        self.assertEqual(show.finish(self.path, h, edge), lab.expected(h, edge))

    def test_mutated_handle_cannot_approve_or_release(self):
        h = show.claim(self.path)
        self.assertRegex(h["event"], r"^[0-9a-f]{32}$")
        self.assertRegex(h["owner"], r"^[0-9a-f]{32}$")
        self.assertNotEqual(h["event"], h["owner"])
        self.clock(1000)
        wrong = [
            h | {k: value}
            for k, value in (
                ("owner", h["event"]),
                ("event", h["owner"]),
                ("status", "confirmed"),
                ("lease_until", float(h["lease_until"])),
                ("lease_until", START + 2700),
                ("extra", 1),
            )
        ]
        for key, value in (
            ("sku", "WX-102"),
            ("currency", "USD"),
            ("total", 99001),
            ("total", 99000.0),
            ("revision", 6),
            ("until", START + 10000),
        ):
            wrong.append(h | {"message": h["message"] | {key: value}})
        for bad in [None, [], {}, *wrong]:
            self.assertFalse(show.check(self.path, bad))
            self.assertFalse(show.release(self.path, bad))
            self.assertEqual(show.finish(self.path, bad, times()), lab.STALE)
        self.assertTrue(show.check(self.path, h))
        self.assertEqual(show.finish(self.path, h, times()), lab.expected(h, times()))

    def test_identical_terms_across_devices_do_not_transfer_ownership(self):
        other = self.path.with_name("second.db")
        lab.seed(other)
        h = show.claim(self.path)
        k = show.claim(other)
        self.assertEqual(h["message"], k["message"])
        self.assertNotEqual(h["event"], k["event"])
        self.clock(1000)
        self.assertEqual(show.finish(other, h, times()), lab.STALE)
        self.assertFalse(show.release(other, h))
        self.assertEqual(show.finish(other, k, times()), lab.expected(k, times()))
        self.assertEqual(show.receipt(self.path, k["event"]), lab.EMPTY)
        self.assertTrue(show.check(self.path, h))

    def test_same_millisecond_reconfirmation_after_hold_is_a_new_generation(self):
        h = show.claim(self.path)
        self.assertEqual(watch.sync(self.path, "broken"), {"status": "hold"})
        self.assertFalse(show.check(self.path, h))
        self.assertEqual(lab.confirm(self.path, self.base), h["message"])
        self.assertFalse(show.check(self.path, h))
        k = show.claim(self.path)
        self.assertEqual(k["message"], h["message"])
        self.assertNotEqual(k["event"], h["event"])
        self.clock(1000)
        self.assertEqual(show.finish(self.path, h, times()), lab.STALE)
        self.assertEqual(show.finish(self.path, k, times()), lab.expected(k, times()))

    def test_reclaim_changes_owner_and_only_new_samples_qualify(self):
        h = show.claim(self.path)
        self.clock(1200)
        self.assertTrue(show.release(self.path, h))
        k = show.claim(self.path)
        self.assertNotEqual(h["owner"], k["owner"])
        self.assertEqual(h["event"], k["event"])
        self.clock(2200)
        self.assertFalse(show.release(self.path, h))
        self.assertEqual(show.finish(self.path, h, times()), lab.STALE)
        self.assertEqual(show.finish(self.path, k, times()), SHORT)
        self.assertEqual(
            show.finish(self.path, k, times(1200)), lab.expected(k, times(1200))
        )

    def test_identical_price_next_renewal_only_last_receipt_survives(self):
        h = show.claim(self.path)
        self.clock(1000)
        old = show.finish(self.path, h, times())
        self.assertEqual(old, lab.expected(h, times()))
        self.assertEqual(show.finish(self.path, h, times()), lab.STALE)
        lab.confirm(self.path, self.base, 6)
        k = show.claim(self.path)
        self.assertEqual(k["message"]["total"], h["message"]["total"])
        self.assertNotEqual(k["event"], h["event"])
        self.assertEqual(show.receipt(self.path, h["event"]), old)
        self.clock(2000)
        last = show.finish(self.path, k, times(1000))
        self.assertEqual(last, lab.expected(k, times(1000)))
        self.assertEqual(show.receipt(self.path, h["event"]), lab.EMPTY)
        self.assertEqual(show.receipt(self.path, k["event"]), last)
        watch.revoke(self.path)
        self.assertEqual(show.receipt(self.path, k["event"]), lab.EMPTY)
        self.assertEqual(show.claim(self.path), lab.EMPTY)

    def test_legacy_take_bypasses_lease_so_consumers_must_not_mix(self):
        h = show.claim(self.path)
        self.assertEqual(watch.take(self.path), h["message"])
        self.clock(1100)
        self.assertEqual(show.finish(self.path, h, times()), lab.STALE)
        self.assertEqual(show.receipt(self.path, h["event"]), lab.EMPTY)
        self.assertEqual(watch.inbox(self.path), lab.EMPTY)


class Processes(unittest.TestCase):
    def test_eight_competing_private_processes(self):
        with TemporaryDirectory() as home, lab.pool() as peers:
            overlaps, gap = lab.contention(peers, Path(home).resolve() / "db")
            self.assertEqual(len(peers), 8)
            self.assertGreater(min(overlaps), 0)
            self.assertLessEqual(gap, 150)

    def test_process_killed_before_or_after_commit(self):
        with TemporaryDirectory() as home:
            lab.lost_replies(Path(home).resolve())
