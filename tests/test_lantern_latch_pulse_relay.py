"""Compare local slot decisions to complete price paths and committed watch cursors."""

import random
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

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
from tools import lantern_latch_pulse_relay as relay


def unread(history, caps, cursor):
    """Track actual exits and entries directly, independent of either price index."""
    result = {}
    for n in range(cursor + 1, len(history) + 1):
        before, current = history[n - 2 : n]
        for sku, cap in caps.items():
            if current[sku] > cap:
                result.pop(sku, None)
            elif before[sku] > cap:
                result[sku] = n
    return result


class Relay(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.source = self.root / "source.db"
        self.now = START
        self.enterContext(patch.object(p.f, "now", side_effect=lambda: self.now))
        self.history = []

    def edit(self, totals, **kwargs):
        self.now = START + len(self.history) * 1000
        result = live.capture(self.source, SHOP, export(self.now, totals, **kwargs))
        self.history.append(dict(zip((A, B), totals, strict=True)))
        self.assertEqual(result["through"], len(self.history))

    def message(self, reason, slots):
        return {
            "reason": reason,
            "slots": slots,
            "through": len(self.history),
            "may_display": False,
        }

    def new(self, **kwargs):
        return relay.Relay(self.source, SHOP, self.devices, **kwargs)

    def begin(self, limits, initial=HIGH, **kwargs):
        self.edit(initial)
        self.devices = [self.root / f"device-{i}.db" for i in range(1, len(limits) + 1)]
        for path, caps in zip(self.devices, limits, strict=True):
            live.enroll(path, self.source, SHOP, caps)
        listener = self.new(**kwargs)
        self.assertEqual(listener.scan("startup", 0), self.message("startup", []))
        return listener

    def receive(self, slot):
        return live.follow(self.devices[slot - 1], self.source, SHOP)

    def test_newer_receipt_skips_old_snapshot_and_preserves_other_devices(self):
        listener = self.begin([CAPS, CAPS])
        old = listener._read()
        self.edit(LOW)
        self.assertEqual(self.receive(1)["through"], 2)
        self.assertEqual(listener._preview(1, old), (CAPS, {}))
        self.assertEqual(listener.scan("signal", 1), self.message("signal", [2]))
        old = listener._read()
        self.now += 1000
        heartbeat = live.capture(self.source, SHOP, export(self.now, LOW))
        self.assertEqual((heartbeat["status"], heartbeat["through"]), ("observed", 2))
        self.assertEqual(self.receive(2)["through"], 2)
        self.assertEqual(listener._preview(2, old), (CAPS, {}))
        self.assertIsNone(listener.retry_due(6))
        self.assertEqual(listener.scan("timer", 8), self.message("timer", []))

    def test_advanced_device_state_requires_confirmation_by_the_current_source(self):
        listener = self.begin([CAPS] * 4)
        old = listener._read()
        self.edit(LOW)
        for i, path in enumerate(self.devices, 1):
            self.receive(i)
            with p.locked(path, "agent") as data:
                if i == 1:
                    data["head"][0] += 1
                elif i == 2:
                    data["continuous"]["seen"] += 1
                elif i == 3:
                    data["continuous"]["stamp"] = "0" * 64
                else:
                    data["continuous"]["uid"] = "other-source"
            with self.subTest(slot=i), self.assertRaises(ValueError):
                listener._preview(i, old)

    def test_expiry_rechecked_after_a_slow_scan_and_retry(self):
        listener = self.begin([{A: 100000}, {B: 100000}, CAPS])
        self.edit(LOW, ends=(3, 9))
        preview = listener._preview

        def slow(i, state):
            result = preview(i, state)
            self.now += 1000
            return result

        with patch.object(listener, "_preview", side_effect=slow):
            # Although the first preview sees A, it expires before dispatch.
            self.assertEqual(listener.scan("signal", 1), self.message("signal", [2, 3]))
            self.now = START + 7000
            # Both remaining previews begin before B expires, the last one
            # finishes exactly on its exclusive deadline.
            self.assertIsNone(listener.retry_due(7))

    def test_sorted_ranges_include_low_exclude_high_and_merge_simultaneous_skus(self):
        limits = [{A: x} for x in (110000, 99000, 98999, 100000, 109999, 100000)]
        limits += [CAPS, {B: 98000}, {B: 98000 - 1}]
        listener = self.begin(limits, initial=(99000, 102000))
        self.edit((110000, 103000))
        self.edit(LOW)
        # A returned to the exact enrollment price. The intervening peak
        # still causes entries, including two equal caps and a two-SKU slot.
        chosen = [2, 4, 5, 6, 7, 8]
        with patch.object(listener, "_preview", wraps=listener._preview) as read:
            self.assertEqual(listener.scan("signal", 2), self.message("signal", chosen))
            self.assertCountEqual(
                [call.args[0] for call in read.call_args_list], chosen
            )
            read.reset_mock()
            self.assertEqual(listener.scan("signal", 2.1), self.message("signal", []))
            read.assert_not_called()
        self.assertEqual(
            self.receive(7)["pending"],
            {
                A: {"origin": 3, "through": 3, "total": 99000},
                B: {"origin": 3, "through": 3, "total": 98000},
            },
        )
        self.edit((98000, 98000))
        self.assertEqual(listener.scan("signal", 3), self.message("signal", [3]))

    def test_cut_exactly_at_enrollment_or_after_it(self):
        limits = [{A: 100000}, {A: 102000}, {A: 99969}, {B: 100000}, CAPS]
        first = self.begin(limits)
        later = self.new()
        later.scan("startup", 0)
        for n in range(1, 33):
            self.edit((100001 - n, HIGH[1]))
        # The device knows its own first price even after the seller clipped it.
        self.assertEqual(first.scan("signal", 32), self.message("signal", [1, 3, 5]))
        self.edit((99968, LOW[1]))
        # The first entry is now unknown. The lower cap has a newer proof,
        # and a missing proof on A must not block a valid B for the same watch.
        self.assertEqual(later.scan("signal", 33), self.message("signal", [3, 4, 5]))
        self.assertEqual(self.receive(1)["unknown"], [A])
        self.assertEqual(self.receive(3)["pending"][A]["origin"], 33)
        both = self.receive(5)
        self.assertEqual(both["unknown"], [A])
        self.assertEqual(
            both["pending"], {B: {"origin": 34, "through": 34, "total": 98000}}
        )

    def test_seeded_coalescing_timers_and_receipts_against_every_transition(self):
        rng = random.Random(7559)
        prices = range(96000, 105000, 1000)
        limits = [
            {k: rng.choice(prices) for k in rng.choice(((A,), (B,), (A, B)))}
            for _ in range(14)
        ]
        listener = self.begin(limits, retry=2)
        cursors = [1] * len(limits)
        previous = 1
        for turn in range(1, 41):
            # A small price alphabet keeps every relevant suffix maximum.
            # Skip one or more commits between scans without losing the oracle.
            for _ in range(rng.randint(1, 4)):
                while True:
                    totals = (rng.choice(prices), rng.choice(prices))
                    if totals != tuple(self.history[-1].values()):
                        break
                self.edit(totals)
            tick = turn * 5
            reason = "timer" if turn % 5 == 0 else "signal"
            requested = {}
            for i, caps in enumerate(limits, 1):
                entries = unread(self.history, caps, cursors[i - 1])
                if entries and (reason == "timer" or max(entries.values()) > previous):
                    requested[i] = entries
            expected = self.message(reason, list(requested))
            self.assertEqual(listener.scan(reason, tick), expected, turn)
            previous = len(self.history)
            missed = []
            for slot, entries in requested.items():
                if rng.randrange(3) == 0:
                    missed.append(slot)
                    continue
                done = self.receive(slot)
                self.assertEqual(done["status"], "updated")
                self.assertFalse(done["unknown"])
                for sku, origin in entries.items():
                    self.assertEqual(done["pending"][sku]["origin"], origin)
                cursors[slot - 1] = done["through"]
            self.assertIsNone(listener.retry_due(tick + 1.99))
            retry = self.message("retry", missed) if missed else None
            self.assertEqual(listener.retry_due(tick + 2), retry, turn)
            self.assertIsNone(listener.retry_due(tick + 3))
            for slot in missed:
                if rng.randrange(2):
                    cursors[slot - 1] = self.receive(slot)["through"]

    def test_expiration_filters_individual_items_and_stale_sources_fail(self):
        listener = self.begin([{A: 100000}, {B: 100000}, CAPS])
        self.edit(LOW, ends=(3, 9))
        self.assertEqual(listener.scan("signal", 1), self.message("signal", [1, 2, 3]))
        self.now = START + 6000
        self.assertEqual(listener.retry_due(6), self.message("retry", [2, 3]))
        self.now = START + 9000
        self.assertEqual(listener.scan("timer", 9), self.message("timer", []))
        self.assertEqual(self.new().scan("startup", 9), self.message("startup", []))
        self.now = START + 91001
        with self.assertRaises(ValueError):
            listener.scan("signal", 91)
        with self.assertRaises(ValueError):
            relay.collect(self.source, SHOP, self.devices)

    def test_reentry_cancels_old_retry_and_earns_its_own(self):
        listener = self.begin([{A: 100000}])
        self.edit(LOW)
        self.assertEqual(listener.scan("signal", 1), self.message("signal", [1]))
        self.edit(HIGH)
        self.edit(LOW)
        self.assertIsNone(listener.retry_due(6))
        self.assertEqual(listener.scan("signal", 7), self.message("signal", [1]))
        self.edit((98000, LOW[1]))
        self.assertEqual(listener.scan("signal", 8), self.message("signal", []))
        self.assertIsNone(listener.retry_due(11.99))
        self.assertEqual(listener.retry_due(12), self.message("retry", [1]))
        self.assertIsNone(listener.retry_due(20))
        self.assertEqual(
            self.receive(1)["pending"][A], {"origin": 4, "through": 5, "total": 98000}
        )

    def test_restart_reconciles_only_unread_slots_and_withdrawals(self):
        listener = self.begin([CAPS, CAPS, CAPS])
        self.edit(LOW)
        self.assertEqual(listener.scan("signal", 1), self.message("signal", [1, 2, 3]))
        self.assertEqual(set(self.receive(1)["pending"]), set(CAPS))
        restart = self.new()
        self.assertEqual(restart.scan("startup", 2), self.message("startup", [2, 3]))
        live.withdraw(self.devices[2])
        self.assertEqual(restart.retry_due(7), self.message("retry", [2]))
        self.assertEqual(set(self.receive(2)["pending"]), set(CAPS))
        self.assertEqual(restart.scan("timer", 10), self.message("timer", []))
        self.assertEqual(self.new().scan("startup", 11), self.message("startup", []))
        self.assertEqual(self.receive(3)["status"], "withdrawn")
