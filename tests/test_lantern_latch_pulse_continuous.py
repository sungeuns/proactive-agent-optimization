"""Local per-item recovery across long gaps using independent SQLite files."""

import shutil
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from tests import test_lantern_latch_pulse_local as fixtures
from tests.test_lantern_latch_pulse_local import (
    CAPS,
    HIGH,
    LOW,
    SHOP,
    START,
    A,
    B,
    export,
)
from tools import lantern_latch_pulse as p
from tools import lantern_latch_pulse_continuous as live
from tools import lantern_latch_pulse_local as local


class Continuous(unittest.TestCase):
    setUp = fixtures.Local.setUp
    quotes = fixtures.Local.quotes

    def capture(self, sec, totals=HIGH, **kw):
        self.now = START + sec * 1000
        return live.capture(self.source, SHOP, export(self.now, totals, **kw))

    def begin(self, totals=HIGH, caps=CAPS):
        self.capture(0, totals)
        self.assertEqual(
            live.enroll(self.device, self.source, SHOP, caps),
            {
                "status": "enrolled",
                "through": 1,
                "unknown": [],
                "pending": {},
                "may_display": False,
            },
        )

    def follow(self, **kwargs):
        return live.follow(self.device, self.source, SHOP, **kwargs)

    def visit(self, **kwargs):
        return live.visit(
            self.device,
            self.source,
            SHOP,
            allowed=self.allowed,
            carts=self.carts,
            emit=self.emit,
            **kwargs,
        )

    def test_long_gap_preserves_quiet_reentry_and_latest_busy_crossing(self):
        self.begin(LOW)
        self.capture(1, HIGH)
        for sec in range(2, 81):
            self.capture(sec, (LOW[0], HIGH[1] if sec % 2 else LOW[1]))
        result = self.follow()
        self.assertEqual(result["unknown"], [])
        self.assertEqual(
            result["pending"],
            {
                A: {"origin": 3, "through": 81, "total": LOW[0]},
                B: {"origin": 81, "through": 81, "total": LOW[1]},
            },
        )
        self.assertEqual(self.visit()["cards"], [[A, LOW[0], 3], [B, LOW[1], 81]])
        self.assertEqual(self.visit()["status"], "replayed")
        self.capture(81, (LOW[0] - 1, LOW[1]))
        self.assertEqual(self.follow()["pending"], {})
        self.emit.assert_called_once()
        self.carts.assert_called_once()

    def test_exact_boundary_then_one_item_unknown_across_repeated_wakes(self):
        self.begin()
        early = self.device.with_name("early.db")
        already_low = self.device.with_name("already-low.db")
        live.enroll(early, self.source, SHOP, CAPS)
        live.enroll(already_low, self.source, SHOP, {A: HIGH[0]})
        for sec in range(1, 33):
            self.capture(sec, (100001 - sec, HIGH[1]))
        # The dropped price at revision 1 is still on each enrolled device.
        before = live.follow(early, self.source, SHOP)
        self.assertEqual(before["through"], 33)
        self.assertEqual(before["unknown"], [])
        self.assertEqual(before["pending"][A]["origin"], 2)
        below = live.follow(already_low, self.source, SHOP)
        self.assertEqual((below["unknown"], below["pending"]), ([], {}))
        self.capture(33, (99968, LOW[1]))
        # A user who already saw the crossing retains that evidence.
        self.assertEqual(
            live.follow(early, self.source, SHOP)["pending"][A]["origin"], 2
        )
        for _ in range(2):
            result = self.follow()
            self.assertEqual(result["unknown"], [A])
            self.assertEqual(
                result["pending"], {B: {"origin": 34, "through": 34, "total": LOW[1]}}
            )
        self.assertEqual(self.visit()["cards"], [[B, LOW[1], 34]])
        self.carts.assert_called_once_with((B,))
        self.emit.assert_called_once()
        self.assertEqual(self.capture(34, (99968, LOW[1]))["status"], "observed")
        self.assertEqual(self.follow()["unknown"], [A])
        self.capture(35, LOW)
        self.capture(36, (100000, LOW[1]))
        self.assertEqual(self.follow()["unknown"], [A])
        self.assertEqual(self.visit()["status"], "empty")
        self.carts.assert_called_once()
        self.capture(37, (100001, LOW[1]))
        self.assertEqual(self.follow()["unknown"], [])
        self.assertEqual(self.follow()["pending"], {})
        self.assertEqual(self.capture(38, LOW)["through"], 38)
        self.assertEqual(self.visit()["cards"], [[A, LOW[0], 38]])

    def test_lost_pending_is_held_until_provable_reentry_between_visits(self):
        self.begin()
        self.capture(1, LOW)
        self.assertEqual(set(self.follow()["pending"]), set(CAPS))
        self.capture(2, HIGH)
        for sec in range(3, 36):
            self.capture(sec, (100003 - sec, 100003 - sec))
        for _ in range(2):
            result = self.follow()
            self.assertEqual(result["unknown"], [A, B])
            self.assertEqual(result["pending"], {})
            self.assertEqual(self.visit()["status"], "empty")
        self.carts.assert_not_called()
        self.emit.assert_not_called()
        self.capture(36, (HIGH[0], LOW[1]))
        self.capture(37, LOW)
        result = self.follow()
        self.assertEqual(result["unknown"], [B])
        self.assertEqual(
            result["pending"], {A: {"origin": 38, "through": 38, "total": LOW[0]}}
        )
        self.assertEqual(self.visit()["cards"], [[A, LOW[0], 38]])
        self.carts.assert_called_once_with((A,))

    def test_unwatched_overflow_is_private_and_no_initial_notification(self):
        self.begin(LOW, {B: CAPS[B]})
        for sec in range(1, 45):
            self.capture(sec, (100001 - sec, LOW[1]))
        merchant = self.source.read_bytes()
        resumed = self.follow()
        self.assertEqual(resumed["unknown"], [])
        self.assertEqual(resumed["pending"], {})
        late = self.device.with_name("late.db")
        enrolled = live.enroll(late, self.source, SHOP, CAPS)
        self.assertEqual((enrolled["pending"], enrolled["unknown"]), ({}, []))
        self.assertEqual(self.visit()["status"], "empty")
        self.carts.assert_not_called()
        self.emit.assert_not_called()
        self.assertEqual(self.source.read_bytes(), merchant)

    def test_only_terms_change_revision_and_cart_must_match_components(self):
        self.begin()
        for sec, fees, ends, status, seq in (
            (1, (4000, 4000), (600, 700), "changed", 2),
            (1, (4000, 4000), (600, 700), "duplicate", 2),
            (2, (4000, 4000), (600, 700), "observed", 2),
            (3, (3000, 4000), (600, 700), "changed", 3),
            (4, (3000, 4000), (601, 700), "changed", 4),
        ):
            self.assertEqual(
                self.capture(sec, LOW, fees=fees, ends=ends),
                {"through": seq, "observed": self.now, "status": status},
            )
        self.assertEqual(self.visit()["cards"], [[B, LOW[1], 2]])
        self.assertEqual(
            self.follow()["pending"][A], {"origin": 2, "through": 4, "total": LOW[0]}
        )
        self.capture(5, LOW)
        self.assertEqual(self.visit()["cards"], [[A, LOW[0], 2]])

    def test_no_permission_no_date_and_expiry_during_checkout(self):
        self.begin()
        self.capture(1, LOW, ends=(None, None))
        self.allowed.return_value = False
        self.assertEqual(self.visit()["status"], "denied")
        self.allowed.return_value = True
        self.assertEqual(self.visit()["status"], "undated")
        self.carts.assert_not_called()
        self.capture(2, LOW, ends=(3, None))

        def cross_deadline(keys):
            result = self.quotes(keys)
            self.now += 300
            return result

        self.carts.side_effect = cross_deadline
        self.assertEqual(self.visit()["cards"], [])
        self.carts.assert_called_once_with((A,))
        self.emit.assert_not_called()
        self.assertEqual(set(self.follow()["pending"]), set(CAPS))

    def test_stale_source_rejected_then_heartbeat_recovers(self):
        self.begin()
        self.capture(1, LOW)
        peer = self.device.with_name("later.db")
        for now in (START, START + 91001):
            self.now = now
            with self.assertRaises(ValueError):
                self.follow()
            with self.assertRaises(ValueError):
                self.visit()
            with self.assertRaises(ValueError):
                live.enroll(peer, self.source, SHOP, CAPS)
            self.assertFalse(peer.exists())
        self.emit.assert_not_called()
        self.carts.assert_not_called()
        self.assertEqual(self.capture(92, LOW)["status"], "observed")
        self.assertEqual(self.visit()["cards"], [[A, LOW[0], 2], [B, LOW[1], 2]])

    def test_backdated_future_conflicting_or_relabelled_files_are_atomic(self):
        self.begin()
        self.capture(1)
        self.now += 1000
        for raw in (
            export(START, LOW),
            export(START + 1000, LOW),
            export(self.now + 1000, LOW),
            export(self.now, LOW, codes=("new book", "leaf")),
            export(self.now, LOW, skus=(A, "JUICE")),
            export(self.now, LOW).replace(b"in_stock", b"out_of_stock", 1),
        ):
            with self.assertRaises(ValueError):
                live.capture(self.source, SHOP, raw)
        self.assertEqual(self.follow()["through"], 1)
        self.assertEqual(self.capture(2, LOW)["through"], 2)
        self.assertEqual(set(self.follow()["pending"]), set(CAPS))

    def test_wrong_series_rollback_replacement_and_mixed_formats_refused(self):
        self.begin()
        past = self.source.with_name("before.db")
        shutil.copy2(self.source, past)
        self.capture(1, LOW)
        self.follow()
        other = self.source.with_name("same-contents.db")
        old = self.source.with_name("legacy-shop.db")
        old_device = self.device.with_name("legacy-agent.db")
        for api, source in ((live, other), (local, old)):
            api.capture(source, SHOP, export(START))
            api.capture(source, SHOP, export(self.now, LOW))
        local.enroll(old_device, old, SHOP, CAPS)
        for api, device, source, series in (
            (live, self.device, self.source, "Elsewhere"),
            (live, self.device, past, SHOP),
            (live, self.device, other, SHOP),
            (live, self.device, old, SHOP),
            (live, old_device, self.source, SHOP),
            (local, self.device, old, SHOP),
            (local, old_device, self.source, SHOP),
        ):
            with (
                self.subTest(api=api, source=source, device=device),
                self.assertRaises(ValueError),
            ):
                api.follow(device, source, series)
        for api, source in ((live, old), (local, self.source)):
            with self.assertRaises(ValueError):
                api.capture(source, SHOP, export(self.now, LOW))
            with self.assertRaises(ValueError):
                api.enroll(self.device.with_name("mixed.db"), source, SHOP, CAPS)
        self.assertEqual(set(self.follow()["pending"]), set(CAPS))
        with self.assertRaises(ValueError):
            live.withdraw(old_device)
        self.assertEqual(local.follow(old_device, old, SHOP)["pending"], {})

    def test_damaged_history_or_stamp_holds_the_entire_snapshot(self):
        self.begin()
        self.capture(1, LOW)
        for field in ("history", "stamp", "seen"):
            damaged = self.source.with_name(f"damaged-{field}.db")
            shutil.copy2(self.source, damaged)
            with p.locked(damaged, live.ROLE) as state:
                if field == "history":
                    # Still decreasing and plausible, but no longer the saved price.
                    state["history"][A][1][0][0] -= 1
                elif field == "seen":
                    state["seen"] += 1
                else:
                    state["stamp"] = "0" * 64
            with self.subTest(field=field), self.assertRaises(ValueError):
                live.follow(self.device, damaged, SHOP)
            with self.assertRaises(ValueError):
                live.capture(damaged, SHOP, export(self.now, LOW))
        self.assertEqual(self.follow()["status"], "updated")
        self.assertEqual(set(self.follow()["pending"]), set(CAPS))

    def test_unchanged_observation_during_cart_keeps_the_same_revision(self):
        self.begin()
        self.capture(1, LOW)

        def refresh(keys):
            reply = self.quotes(keys)
            self.assertEqual(self.capture(2, LOW)["status"], "observed")
            return reply

        self.carts.side_effect = refresh
        self.assertEqual(self.visit()["cards"], [[A, LOW[0], 2], [B, LOW[1], 2]])
        self.assertEqual(self.visit()["status"], "replayed")
        self.emit.assert_called_once()
        self.carts.assert_called_once()

    def test_withdrawal_during_checkout_is_final(self):
        self.begin()
        self.capture(1, LOW)

        def revoke(keys):
            p.withdraw(self.device)
            return self.quotes(keys)

        self.carts.side_effect = revoke
        self.assertEqual(self.visit()["status"], "withdrawn")
        self.capture(2)
        self.capture(3, LOW)
        self.assertEqual(self.visit()["status"], "withdrawn")
        reply = self.follow()
        self.assertEqual(
            (reply["status"], reply["pending"], reply["unknown"]), ("withdrawn", {}, [])
        )
        self.carts.assert_called_once()
        self.emit.assert_not_called()

    def test_change_during_cart_blocks_handoff(self):
        self.begin()
        self.capture(1, LOW)

        def increase(keys):
            reply = self.quotes(keys)
            self.capture(2, HIGH)
            return reply

        self.carts.side_effect = increase
        self.assertIn(self.visit()["status"], ("denied", "superseded"))
        self.emit.assert_not_called()
        self.assertEqual(self.follow()["pending"], {})

    def test_parallel_poll_and_visit_do_not_duplicate_work(self):
        barrier = Barrier(5, timeout=5)

        def publish(_):
            barrier.wait()
            return live.capture(self.source, SHOP, export(self.now))["status"]

        def visit(_):
            barrier.wait()
            return self.visit(capacity=1)["status"]

        with ThreadPoolExecutor(5) as pool:
            self.assertCountEqual(
                list(pool.map(publish, range(5))), ["created"] + ["duplicate"] * 4
            )
            live.enroll(self.device, self.source, SHOP, CAPS)
            self.capture(1, LOW)
            self.assertEqual(list(pool.map(visit, range(5))).count("accepted"), 1)
        self.emit.assert_called_once()
        self.carts.assert_called_once_with((A,))
        self.assertEqual(self.visit(page=2, capacity=1)["cards"], [[B, LOW[1], 2]])
        self.assertEqual(self.visit(page=2, capacity=1)["status"], "replayed")
        for path in (self.source, self.device):
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
