"""Offline cross-checks for equal daily budgets and the shared weekly reserve."""

import json
import unittest
from datetime import datetime, timedelta, timezone
from itertools import product

from tools.lantern_latch_pulse_gap_compare import compare

DAY, WEEK = 86400, 7 * 86400
MONDAY = datetime.fromisoformat("2024-04-01T00:00:00+09:00")
A, B, C = "watch_001", "watch_002", "other_003"
PRICES = {A: 119, B: 119, C: 119}
CAPS = {A: 100, B: 100}


def inputs(changes, start=-28 * DAY, stop=WEEK, utc=False):
    """Relative dates refer to the first evaluation midnight, in KST."""

    def stamp(t):
        value = MONDAY + timedelta(seconds=t)
        return (value.astimezone(timezone.utc) if utc else value).isoformat()

    def full(t):
        return (
            "id,price,shipping,availability,observed_at\n"
            + "".join(
                f"{sku},{total - 4} KRW,KR:::4 KRW,in_stock,{stamp(t)}\n"
                for sku, total in prices.items()
            )
        ).encode()

    prices = PRICES.copy()
    opening = full(start)
    raw = ["row,observed_at,id,before_total,after_total\n"]
    for i, (t, sku, new) in enumerate(changes, 1):
        raw.append(f"{i},{stamp(t)},{sku},{prices[sku]} KRW,{new} KRW\n")
        prices[sku] = new
    return len(changes), opening, "".join(raw).encode(), full(stop)


def reference(changes, caps, delay, phase):
    """Poll the latest active origins directly, without forming intervals."""
    prices = PRICES.copy()
    signals = 0
    arrivals = set()
    starts = set()
    for t, sku, new in changes:
        old, prices[sku] = prices[sku], new
        if t > 0 and new < old:
            signals += 1
            if new <= caps.get(sku, 0) < old:
                starts.add((sku, t))
                if t + delay < WEEK:
                    arrivals.add(t + delay)
    first, extra = [], []
    for d in range(7):
        today = sorted(t for t in arrivals if t // DAY == d)
        first.append(today[0] if today else (d + 1) * DAY - 1)
        extra.extend(today[1:])
    plans = {
        "fixed": [d * DAY + 37800 for d in range(7)],
        "public": [d * DAY + phase for d in range(7)],
        "hourly": list(range(1800, WEEK, 3600)),
        "trigger": first,
        "reserve": sorted(first + extra[:7]),
    }
    arms = {}
    for name, ticks in plans.items():
        i = 0
        active, found = {}, {}
        for tick in [*ticks, WEEK]:
            while i < len(changes) and changes[i][0] <= tick:
                t, sku, new = changes[i]
                i += 1
                if (sku, t) in starts:
                    active[sku] = t
                elif new > caps.get(sku, 0):
                    active.pop(sku, None)
            for sku, t in active.items():
                found.setdefault((sku, t), tick - t)
        quick = sum(wait <= 10800 for wait in found.values())
        arms[name] = {
            "requests": len(ticks) + 1,
            "within3h": quick,
            "late": len(found) - quick,
            "missed": len(starts) - len(found),
        }
    return signals, len(starts), arms


class CompareTest(unittest.TestCase):
    def check_run(self, changes, caps=CAPS, delay=0, hour=12, utc=False):
        result = compare(*inputs(changes, utc=utc), caps.copy(), delay)
        signals, episodes, arms = reference(changes, caps, delay, 3600 * hour + 1800)
        self.assertEqual(result["status"], "compare")
        self.assertEqual(result["daily_kst"], f"{hour:02d}:30")
        self.assertEqual(result["delay_seconds"], delay)
        self.assertEqual(result["signals"], signals)
        self.assertEqual(result["episodes"], episodes)
        for key in ("sent", "may_display", "scheduled"):
            self.assertIs(result[key], False)
        for name, expected in arms.items():
            actual = result["arms"][name]
            self.assertEqual({k: actual[k] for k in expected}, expected, name)
        for private in (*PRICES, "KRW", "caps"):
            self.assertNotIn(private, json.dumps(result))
        return result

    def test_empty_window_and_exact_35_local_days(self):
        self.check_run([])
        for start, stop in (
            (-28 * DAY, WEEK + 1),
            (-28 * DAY, WEEK - 1),
            (-28 * DAY + 1, WEEK + 1),
            (-28 * DAY + 15 * 3600, WEEK + 15 * 3600),
        ):
            with self.subTest(start=start, stop=stop), self.assertRaises(ValueError):
                compare(*inputs([], start, stop), CAPS)

    def test_cutoff_drop_sets_public_clock_without_triggering_a_visit(self):
        # The drop at t=0 belongs to training. Its delayed hint must not
        # consume day one's only trigger. A further in-cap drop is no entry.
        changes = [
            (0, A, 100),
            (1, C, 101),
            (2, A, 96),
            (300, B, 100),
            (500, B, 101),
            (DAY, A, 119),
            (DAY + 1, A, 100),
            (WEEK, B, 98),
        ]
        result = self.check_run(changes, delay=100, hour=0, utc=True)
        self.assertEqual(result["arms"]["trigger"]["within3h"], 3)
        self.check_run(changes, {B: 100}, delay=100, hour=0)
        self.check_run(changes, {A: 95}, delay=100, hour=0)

    def test_public_training_counts_unwatched_and_repeated_drop_seconds(self):
        early = -DAY + 5400
        changes = [
            (early, C, 105),
            (early, B, 118),
            (-DAY + 37800, A, 100),
            (1, A, 119),
            (37800, A, 100),
            (37800, B, 100),
            (37801, C, 99),
        ]
        # Two drops at 01:30 outweigh one at 10:30. Testing changes neither
        # the public choice nor the last training price on the device.
        self.check_run(changes, {A: 100}, hour=1)
        self.check_run(changes, hour=1)
        self.check_run(changes[:3], hour=1)

    def test_three_hour_equality_expiry_and_latest_origin(self):
        changes = [
            (37800 - 10801, A, 100),
            (37800 - 10800, B, 100),
            (DAY + 1, A, 119),
            (DAY + 2, A, 100),
            (DAY + 37800, A, 119),
            (WEEK - 1, B, 119),
            (WEEK, B, 100),
        ]
        r = self.check_run(changes)
        self.assertEqual(
            tuple(r["arms"]["fixed"][k] for k in ("within3h", "late", "missed")),
            (2, 1, 1),
        )
        for delay in (1, 10800, 10801, DAY):
            self.check_run(changes, delay=delay)

    def test_delayed_expired_arrival_uses_next_days_check_and_fallback(self):
        changes = [
            (DAY - 2, A, 100),
            (DAY - 1, A, 119),
            (DAY + 3, B, 99),
            (DAY + 10, B, 119),
            (WEEK - 1, A, 100),
            (WEEK, A, 119),
        ]
        result = self.check_run(changes, delay=2)
        self.assertEqual(result["arms"]["trigger"]["missed"], 2)
        self.assertEqual(result["arms"]["reserve"]["missed"], 1)

    def test_reserve_is_weekly_and_batched_across_products(self):
        changes = []
        for day in (0, 1, 6):
            for offset in range(1, 9):
                t = day * DAY + 60 * offset
                changes.extend(
                    [(t, B, 100), (t, A, 100), (t + 30, A, 119), (t + 30, B, 119)]
                )
        result = self.check_run(changes)
        self.assertEqual(result["arms"]["reserve"]["requests"], 15)
        self.assertEqual(result["arms"]["reserve"]["within3h"], 20)
        self.assertEqual(result["arms"]["trigger"]["within3h"], 6)

    def test_small_paths_vs_independent_latest_origin_scan(self):
        times = (1, 1800, 37800, DAY - 1, DAY, WEEK)
        for bits in product((100, 119), repeat=len(times)):
            changes = []
            previous = 119
            for t, value in zip(times, bits, strict=True):
                if value != previous:
                    changes.append((t, A, value))
                    previous = value
            for delay in (0, 1, DAY):
                with self.subTest(bits=bits, delay=delay):
                    self.check_run(changes, delay=delay)

    def test_reject_invalid_inputs_before_scoring(self):
        args = inputs([(1, A, 100)])
        for delay in (-1, DAY + 1, True, False, 1.0, "0", None):
            with self.subTest(delay=delay), self.assertRaises(ValueError):
                compare(*args, CAPS, delay)
        for caps in (None, {}, [], {"unknown": 100}, {A: True}, {A: 0}, {A: 100.0}):
            with self.subTest(caps=caps), self.assertRaises(ValueError):
                compare(*args, caps)
        n, opening, raw, closing = args
        for bad in (
            (True, opening, raw, closing),
            (n + 1, opening, raw, closing),
            (n, opening, raw.replace(b"119 KRW", b"118 KRW"), closing),
            (n, opening, raw, closing.replace(b"96 KRW", b"95 KRW")),
            (n, opening, raw, closing.replace(C.encode(), b"another_item")),
            inputs([(1, A, 99), (1, A, 100)]),
            inputs([(2, A, 100), (1, B, 100)]),
        ):
            with self.assertRaises(ValueError):
                compare(*bad, CAPS)
