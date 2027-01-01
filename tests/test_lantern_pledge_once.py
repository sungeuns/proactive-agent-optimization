"""Exercise the one extra read with disposable SQLite files and local cart fixtures."""

import sqlite3
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from threading import Barrier
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from examples.lantern.board import SALE
from tests.test_lantern_blend import Trial
from tools import lantern_pledge_once as once
from tools.lantern_cart import MAX


def unexpected(*args):
    raise AssertionError("Repeated or unauthorized callback")


def visit(t, *, grant=None, timeout=0, **overrides):
    options = {
        "candidate": t.candidate,
        "expected_code": SALE.code,
        "explicitly_unavailable": True,
        "permitted": lambda: True,
        "clock": lambda: t.now,
        "read": lambda: 297700,
    }
    with closing(sqlite3.connect(t.db, timeout=timeout)) as db:
        return once.refresh(db, grant or t.grant, **(options | overrides))


class OneVisit(unittest.TestCase):
    def ready(self, mode="html"):
        t = Trial(self, mode=mode, wakes=1).register()
        status, t.candidate = t.wake()
        self.assertEqual(status, "ready")
        self.assertEqual(t.record(), (None, 1, "spent"))
        return t

    def consumed(self, t):
        result = visit(t, permitted=unexpected, clock=unexpected, read=unexpected)
        self.assertEqual(result, ("spent", None))
        self.assertEqual(t.record(), (None, 1, "spent"))
        self.assertEqual(t.wake(), ("spent", None))
        self.assertEqual((t.reads, len(t.guests)), (3, 1))

    def test_reservation_committed_before_io_and_reentrant_replay(self):
        for mode in ("html", "json"):
            t = self.ready(mode)
            calls = []

            def read(t=t, calls=calls):
                calls.append("read")
                self.assertEqual(
                    visit(t, permitted=unexpected, clock=unexpected, read=unexpected),
                    ("spent", None),
                )
                return 297700

            def clock(t=t, calls=calls):
                calls.append("clock")
                return t.now + len(calls)

            def permitted(calls=calls):
                calls.append("permission")
                return True

            result = visit(t, read=read, clock=clock, permitted=permitted)
            self.assertEqual(result, ("confirmed", t.now + 4))
            self.assertEqual(
                calls, ["permission", "clock", "read", "clock", "permission"]
            )
            self.consumed(t)

    def test_explicit_unavailability_and_consent_must_be_true(self):
        for value in (None, False, 1, "yes"):
            for gate in ("explicitly_unavailable", "permitted"):
                t = self.ready()
                config = (
                    {"explicitly_unavailable": value, "permitted": unexpected}
                    if gate == "explicitly_unavailable"
                    else {"permitted": Mock(return_value=value)}
                )
                self.assertEqual(
                    visit(t, clock=unexpected, read=unexpected, **config),
                    ("denied", None),
                )
                self.consumed(t)

    def test_parallel_callers_share_only_one_committed_visit(self):
        t = self.ready()
        rendezvous = Barrier(4, timeout=10)
        read = Mock(return_value=297700)
        permission = Mock(return_value=True)

        def retry(_):
            rendezvous.wait()
            return visit(t, timeout=5, read=read, permitted=permission)

        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(retry, range(4)))
        self.assertCountEqual(results, [("confirmed", t.now)] + [("spent", None)] * 3)
        read.assert_called_once_with()
        self.assertEqual(permission.call_count, 2)
        self.consumed(t)

    def test_revocation_after_read_precedes_amount_and_expiry(self):
        for value in (None, False, 1):
            t = self.ready()
            end = t.candidate["until"]
            permission = Mock(side_effect=[True, value])
            read = Mock(return_value=302700)
            self.assertEqual(
                visit(
                    t,
                    permitted=permission,
                    clock=Mock(side_effect=[end - 600, end - 599]),
                    read=read,
                ),
                ("denied", None),
            )
            read.assert_called_once_with()
            self.assertEqual(permission.call_count, 2)
            self.consumed(t)

    def test_price_change_or_ambiguous_cart_result_is_terminal(self):
        for amount in (0, True, None, 297700.0, "297700", 297699, 302700):
            t = self.ready()
            self.assertEqual(
                visit(t, read=Mock(return_value=amount)), ("changed", None)
            )
            self.consumed(t)

    def test_deadline_before_and_after_read_and_five_second_ceiling(self):
        for start, finish, expected, calls in (
            (599, None, "expired", 0),
            (600, 599, "expired", 1),
            (600, 600, "confirmed", 1),
            (5600, 600, "confirmed", 1),
        ):
            t = self.ready()
            end = t.candidate["until"]
            ticks = [end - start] if finish is None else [end - start, end - finish]
            read = Mock(return_value=297700)
            self.assertEqual(
                visit(t, clock=Mock(side_effect=ticks), read=read),
                (expected, ticks[-1] if expected == "confirmed" else None),
            )
            self.assertEqual(read.call_count, calls)
            self.consumed(t)

    def test_rollback_noninteger_clock_and_overlong_read(self):
        for first, last in (
            (-1, None),
            (True, None),
            (0.5, None),
            (1, 0),
            (0, 5001),
            (0, True),
        ):
            t = self.ready()
            read = Mock(return_value=297700)
            ticks = [
                offset if type(offset) is bool else t.now + offset
                for offset in (first, last)
                if offset is not None
            ]
            with self.assertRaises(ValueError):
                visit(t, clock=Mock(side_effect=ticks), read=read)
            self.assertEqual(read.call_count, int(last is not None))
            self.consumed(t)

    def test_invalid_candidate_cannot_make_network_call(self):
        for changes in (
            {"krw": 302700},
            {"krw": 297700.0},
            {"without": 312700.0},
            {"without": 302700},
            {"until": True},
            {"until": MAX + 1},
            {"sku": "TEA-52×2 + TEA-51×1"},
            {"coupon": "ABCD9999"},
            {"extra": "ignored"},
        ):
            t = self.ready()
            with self.assertRaises(ValueError):
                visit(t, candidate=t.candidate | changes, read=unexpected)
            self.consumed(t)

    def test_context_code_and_missing_evidence_are_not_inferred(self):
        for code in (None, 1, "beam3172", "BEAM317", "BEAM3172\n", "BEAM３１７２"):
            t = self.ready()
            with self.assertRaises(ValueError):
                visit(
                    t,
                    candidate=t.candidate | {"coupon": code},
                    expected_code=code,
                    read=unexpected,
                )
            self.consumed(t)
        for missing in ("sku", "coupon", "krw", "without", "until"):
            t = self.ready()
            del t.candidate[missing]
            with self.assertRaises(ValueError):
                visit(t, read=unexpected)
            self.consumed(t)

    def test_failures_after_reservation_cannot_retry_even_after_reopen(self):
        for name, side_effect in (
            ("read", TimeoutError()),
            ("clock", OSError()),
            ("clock", [0, OSError()]),
            ("permitted", OSError()),
            ("permitted", [True, OSError()]),
        ):
            t = self.ready()
            if name == "clock" and isinstance(side_effect, list):
                side_effect[0] = t.now
            with self.assertRaises(OSError):
                visit(t, **{name: Mock(side_effect=side_effect)})
            self.consumed(t)

    def test_reject_active_closed_and_second_wake_even_if_spent(self):
        candidate = self.ready().candidate
        for wakes in (1, 2):
            t = Trial(self, wakes=wakes).register()
            t.candidate = candidate
            with self.assertRaises(ValueError):
                visit(t, permitted=unexpected, read=unexpected)
            t.show(2)
            self.assertEqual(t.wake(), ("unchanged", None))
            if wakes == 2:
                t.show(0)
                status, t.candidate = t.wake()
                self.assertEqual(status, "ready")
            self.assertEqual(
                t.record(), (None, wakes, "closed" if wakes == 1 else "spent")
            )
            with self.assertRaises(ValueError):
                visit(t, permitted=unexpected, read=unexpected)

    def test_withdrawn_or_altered_grant_cannot_be_resumed(self):
        t = self.ready()
        revoked = Trial(self, wakes=1).register()
        revoked.allow = False
        self.assertEqual(revoked.wake(), ("revoked", None))
        revoked.candidate = t.candidate
        with self.assertRaises(ValueError):
            visit(revoked, permitted=unexpected, read=unexpected)
        with closing(sqlite3.connect(t.db)) as db, db:
            db.execute("UPDATE ranked SET last=last-1")
        with self.assertRaises(ValueError):
            visit(t, permitted=unexpected, read=unexpected)

    def test_changed_grant_and_caller_transaction_do_not_spend_real_visit(self):
        t = self.ready()
        g = t.grant
        for change in (
            replace(g, wakes=2),
            replace(g, event="better"),
            replace(g, plan=replace(g.plan, watches=g.plan.watches[::-1])),
        ):
            with self.assertRaises(ValueError):
                visit(t, grant=change, permitted=unexpected, read=unexpected)
        with closing(sqlite3.connect(t.db)) as db:
            db.execute("BEGIN IMMEDIATE")
            with self.assertRaises(ValueError):
                once.refresh(
                    db,
                    g,
                    candidate=t.candidate,
                    expected_code=SALE.code,
                    explicitly_unavailable=True,
                    permitted=unexpected,
                    clock=unexpected,
                    read=unexpected,
                )
            self.assertTrue(db.in_transaction)
        self.assertEqual(visit(t), ("confirmed", t.now))
        self.consumed(t)


class Display(unittest.TestCase):
    def test_age_and_expiry_are_independent_inclusive_boundaries(self):
        for delay in (-1, 0, 1, 249, 250, 251, 5001):
            for limit in (None, 0, 250):
                for slack in (599, 600, 601):
                    now = 10000 + delay
                    self.assertEqual(
                        once.allow(
                            consent=True,
                            finished=10000,
                            now=now,
                            until=now + slack,
                            limit=limit,
                        ),
                        delay >= 0
                        and (limit is None or delay <= limit)
                        and slack >= 600,
                    )

    def test_malformed_times_limit_and_withdrawal(self):
        params = {
            "consent": True,
            "finished": 1000,
            "now": 1000,
            "until": 1600,
            "limit": 0,
        }
        self.assertTrue(once.allow(**params))
        for field in ("finished", "now", "until", "limit"):
            for value in (True, -1, float(params[field]), "1", MAX + 1):
                self.assertFalse(once.allow(**(params | {field: value})))
        for value in (False, None, 1, "true"):
            self.assertFalse(once.allow(**(params | {"consent": value})))


if __name__ == "__main__":
    unittest.main()
