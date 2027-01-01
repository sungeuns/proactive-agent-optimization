"""Local FeedBridge wire contract. No credentials, fixtures from shops or delivery."""

import json
import subprocess
import sys
import unittest
from io import BytesIO
from itertools import combinations, permutations, product
from pathlib import Path

from tools import offerwatch_renew_feedbridge as bridge

ROOT = Path(__file__).resolve().parents[1]
T = 1735689600000  # 2025-01-01 00:00:00 UTC
SKU = "OW.A"
ID = "promo-1"


def period(a=1, b=5):
    return {
        "startTime": f"2025-01-01T09:00:{a:02d}+09:00",
        "endTime": f"2025-01-01T00:00:{b:02d}Z",
    }


def row(n=1, *, key=ID, sku=SKU, span=None, display=None):
    attrs = {
        "itemIdInclusion": [sku],
        "promotionEffectiveTimePeriod": period() if span is None else span,
    }
    if display is not None:
        attrs["promotionDisplayTimePeriod"] = display
    return {"promotionId": key, "versionNumber": str(n), "attributes": attrs}


def cancel(n=2, key=ID):
    return {"promotionId": key, "versionNumber": str(n), "withdraw": True}


def outcome(recheck=False, active=0, after=None):
    return {
        "recheck": recheck,
        "active": active,
        "next": None if after is None else T + after,
    }


def packet(offset, *updates):
    return json.dumps({"now": T + offset, "updates": updates}).encode()


def cli(raw, *args):
    return subprocess.run(
        [sys.executable, "-B", "-S", "-m", "tools.offerwatch_renew_feedbridge", *args],
        cwd=ROOT,
        input=raw,
        capture_output=True,
        timeout=10,
        check=False,
    )


class Projection(unittest.TestCase):
    def test_offset_and_millisecond_conversion(self):
        for t, extra in [
            ("2025-01-01T00:00:00Z", 0),
            ("2025-01-01T00:00:00.9+00:00", 900),
            ("2025-01-01T05:30:00.09+05:30", 90),
            ("2024-12-31T20:30:00.009-03:30", 9),
            ("2025-01-01T14:00:00+14:00", 0),
            ("2024-12-31T10:00:00-14:00", 0),
        ]:
            with self.subTest(t=t):
                self.assertEqual(bridge.ms(t), T + extra)
        self.assertEqual(bridge.parse(row()), (ID, 1, (SKU, T + 1000, T + 5000)))

    def test_clock_input_has_no_device_timezone_fallback(self):
        for t in [
            "2025-01-01",
            "2025-01-01T00:00:00",
            "2025-01-01T00:00:00-00:00",
            "2025-01-01T24:00:00Z",
            "2025-01-01T00:00:60Z",
            "2025-02-29T00:00:00Z",
            "2025-01-01T00:00:00.0001Z",
            "2025-01-01T09:00:00+0900",
            "2025-01-01T09:00:00+14:01",
            "2025-01-01T09:00:00+05:60",
            "2000-01-01T00:00:00+01:00",
            "2099-12-31T23:59:59-01:00",
            None,
            T,
            True,
        ]:
            with self.subTest(t=t), self.assertRaises(ValueError):
                bridge.ms(t)
        for bad in (period(4, 4), period(5, 4), {}, [], {**period(), "zone": "UTC"}):
            for event in (row(span=bad), row(display=bad)):
                with self.assertRaises(ValueError):
                    bridge.parse(event)

    def test_allowlist_excludes_authorization_and_unprojected_merchant_data(self):
        # Approval and owner separation are upstream. Never interpret account data
        # or a claimed permission as this CLI's accepted event type.
        attrs = row()["attributes"]
        for extra in (
            {"shop": "B"},
            {"approval": True},
            {"access_token": "secret"},
            {"promotionStatus": {"lastUpdateDate": period()["startTime"]}},
            {"accountId": "secret"},
            {"withdraw": True},
        ):
            with self.assertRaises(ValueError):
                bridge.parse({**row(), **extra})
        for extra in (
            {"couponValueType": "BUY_M_GET_PERCENT_OFF"},
            {"genericRedemptionCode": "secret"},
            {"itemIdExclusion": [SKU]},
            {"cap": 280000},
            {"buyer": "secret"},
        ):
            with self.assertRaises(ValueError):
                bridge.parse({**row(), "attributes": {**attrs, **extra}})
        for items in ([], [SKU, SKU], [SKU, "B"], SKU, [None], [1], ["../A"]):
            with self.assertRaises(ValueError):
                bridge.parse(
                    {**row(), "attributes": {**attrs, "itemIdInclusion": items}}
                )
        for bad in ("", "_A", "A" * 65, "A\n", "<b>", False, 1):
            with self.assertRaises(ValueError):
                bridge.Schedule(bad)
            with self.assertRaises(ValueError):
                bridge.parse(cancel(key=bad))

    def test_revision_is_positive_int64_decimal_text_even_on_withdrawal(self):
        for v in (
            "0",
            "01",
            "+1",
            "-1",
            "1.0",
            "1e3",
            " 1",
            "１",
            None,
            True,
            1,
            str(2**63),
        ):
            for event in (row(), cancel()):
                with self.subTest(v=v), self.assertRaises(ValueError):
                    bridge.parse({**event, "versionNumber": v})
        self.assertEqual(bridge.parse(cancel(2**63 - 1)), (ID, 2**63 - 1, None))
        for value in (None, 1, "true", False):
            with self.assertRaises(ValueError):
                bridge.parse({**cancel(), "withdraw": value})


class Schedule(unittest.TestCase):
    def test_interval_grid_against_discrete_intersection(self):
        spans = tuple(combinations(range(6), 2))
        for effective, display in product(spans, repeat=2):
            active = set(range(*effective)) & set(range(*display))
            boundaries = [t for t in range(6) if ((t in active) != (t - 1 in active))]
            s = bridge.Schedule(SKU)
            offer = row(span=period(*effective), display=period(*display))
            for t in range(6):
                future = next((1000 * b for b in boundaries if b > t), None)
                self.assertEqual(
                    s.apply(T + 1000 * t, [offer] if t == 0 else []),
                    outcome(t in boundaries, int(t in active), future),
                    (effective, display, t),
                )

    def test_half_open_intersection_early_display_or_late_display(self):
        for effective, display in [
            (period(1, 4), period(2, 5)),
            (period(2, 5), period(1, 4)),
        ]:
            s = bridge.Schedule(SKU)
            r = row(span=effective, display=display)
            self.assertEqual(s.apply(T, [r]), outcome(after=2000))
            self.assertEqual(s.apply(T + 1999, []), outcome(after=2000))
            self.assertEqual(s.apply(T + 2000, []), outcome(True, 1, 4000))
            self.assertEqual(s.apply(T + 3999, []), outcome(False, 1, 4000))
            self.assertEqual(s.apply(T + 4000, []), outcome(True))
            self.assertEqual(s.apply(T + 4000, [r]), outcome())

    def test_closed_windows_do_not_create_retroactive_checks(self):
        for display in (period(5, 6), period(6, 7), period(0, 1)):
            s = bridge.Schedule(SKU)
            self.assertEqual(s.apply(T, [row(display=display)]), outcome())
            self.assertEqual(s.apply(T + 3000, []), outcome())
        s = bridge.Schedule(SKU)
        self.assertEqual(s.apply(T, [row()]), outcome(after=1000))
        self.assertEqual(s.apply(T + 5000, []), outcome())
        self.assertEqual(s.apply(T + 5001, [row(3)]), outcome())
        self.assertEqual(s.apply(T + 5002, [row(2, span=period(1, 8))]), outcome())

    def test_delay_extension_and_clipping_replace_prior_deadlines(self):
        s = bridge.Schedule(SKU)
        s.apply(T, [row()])
        self.assertEqual(
            s.apply(T + 1000, [row(2, span=period(3, 5))]), outcome(after=3000)
        )
        self.assertEqual(s.apply(T + 3000, []), outcome(True, 1, 5000))
        self.assertEqual(
            s.apply(T + 4900, [row(3, span=period(3, 9))]), outcome(True, 1, 9000)
        )
        self.assertEqual(s.apply(T + 5000, []), outcome(False, 1, 9000))
        self.assertEqual(s.apply(T + 7000, [row(4, span=period(3, 6))]), outcome(True))
        self.assertEqual(s.apply(T + 9000, []), outcome())

    def test_one_millisecond_window_is_not_rounded_into_a_new_second(self):
        s = bridge.Schedule(SKU)
        r = row(
            span={
                "startTime": "2025-01-01T05:30:00.999+05:30",
                "endTime": "2025-01-01T00:00:01Z",
            }
        )
        self.assertEqual(s.apply(T + 998, [r]), outcome(after=999))
        self.assertEqual(s.apply(T + 999, []), outcome(True, 1, 1000))
        self.assertEqual(s.apply(T + 1000, []), outcome(True))

    def test_one_three_two_and_equal_version_retransmission(self):
        s = bridge.Schedule(SKU)
        self.assertEqual(s.apply(T, [row()]), outcome(after=1000))
        change = row(3, span=period(3, 7))
        self.assertEqual(s.apply(T + 200, [change]), outcome(after=3000))
        self.assertEqual(s.apply(T + 1000, [cancel(2)]), outcome(after=3000))
        self.assertEqual(s.apply(T + 3000, []), outcome(True, 1, 7000))
        same = dict(reversed(list(change.items())))
        self.assertEqual(s.apply(T + 3000, [same, same]), outcome(False, 1, 7000))
        # A higher version may indicate a discount change even with equal dates.
        self.assertEqual(
            s.apply(T + 3001, [row(4, span=period(3, 7))]), outcome(True, 1, 7000)
        )
        self.assertEqual(s.apply(T + 3002, [cancel(5)]), outcome(True))
        self.assertEqual(s.apply(T + 3003, [change, cancel(5)]), outcome())

    def test_arrival_order_same_batch_does_not_leak_transient_state(self):
        for changes in permutations([row(), cancel(2), row(3, span=period(4, 8))]):
            s = bridge.Schedule(SKU)
            self.assertEqual(s.apply(T + 2000, list(changes)), outcome(after=4000))
            self.assertEqual(s.apply(T + 4000, [cancel(4)]), outcome())
        s = bridge.Schedule(SKU)
        self.assertEqual(s.apply(T, [cancel(2), row()]), outcome())

    def test_same_id_other_sku_supersedes_previous_target(self):
        a, b = bridge.Schedule(SKU), bridge.Schedule("B")
        self.assertEqual(a.apply(T + 1000, [row()]), outcome(True, 1, 5000))
        self.assertEqual(b.apply(T + 1000, [row()]), outcome())
        switch = row(2, sku="B")
        self.assertEqual(a.apply(T + 1100, [switch]), outcome(True))
        self.assertEqual(b.apply(T + 1100, [switch]), outcome(True, 1, 5000))
        self.assertEqual(a.apply(T + 1200, [row()]), outcome())
        self.assertEqual(a.apply(T + 1300, [row(3, sku=SKU.lower())]), outcome())

    def test_overlapping_promotions_change_identity_even_at_equal_count(self):
        s = bridge.Schedule(SKU)
        events = [
            row(),
            row(key="next", span=period(5, 9)),
            row(key="ignored", sku="other", span=period(2, 3)),
        ]
        self.assertEqual(s.apply(T + 1500, events), outcome(True, 1, 5000))
        self.assertEqual(s.apply(T + 5000, []), outcome(True, 1, 9000))
        self.assertEqual(
            s.apply(T + 5100, [row(key="third", span=period(4, 6))]),
            outcome(True, 2, 6000),
        )
        self.assertEqual(
            s.apply(T + 5200, [cancel(key="next")]), outcome(True, 1, 6000)
        )
        self.assertEqual(s.apply(T + 6000, []), outcome(True))

    def test_conflict_missing_version_and_backward_clock_stop_schedule(self):
        missing = row(3)
        del missing["versionNumber"]
        for now, updates in [
            (T + 1001, [row(1, sku="B")]),
            (T + 1001, [cancel(1)]),
            (T + 1001, [row(display=period())]),
            (T + 1001, [row(2), missing]),
            (T + 999, []),
            (True, []),
            (T + 1001, {}),
            (T + 1001, [[]]),
        ]:
            s = bridge.Schedule(SKU)
            s.apply(T + 1000, [row()])
            with self.assertRaisesRegex(ValueError, "hold"):
                s.apply(now, updates)
            self.assertEqual(s.live(T + 1001), set())
            with self.assertRaisesRegex(ValueError, "hold"):
                s.apply(T + 2000, [row(4)])

    def test_conflicting_batch_drops_existing_and_partial_state(self):
        s = bridge.Schedule(SKU)
        s.apply(T + 1500, [row(key="old")])
        with self.assertRaisesRegex(ValueError, "hold"):
            s.apply(T + 1600, [row(), cancel(1)])
        self.assertEqual(s.live(T + 1600), set())

    def test_inclusive_batch_and_unique_id_bounds(self):
        s = bridge.Schedule(SKU)
        for i in range(4):
            self.assertEqual(
                s.apply(T, [cancel(key=f"p{i}-{k}") for k in range(256)]), outcome()
            )
        self.assertEqual(s.apply(T, [cancel(3, key="p0-0")]), outcome())
        with self.assertRaises(ValueError):
            s.apply(T, [cancel(key="overflow")])
        with self.assertRaises(ValueError):
            bridge.Schedule(SKU).apply(T, [row()] * 257)


class Stream(unittest.TestCase):
    def test_cli_projects_only_recheck_time_and_count(self):
        raw = b"\r\n".join(
            [
                packet(0, row()),
                packet(1000),
                packet(2000, cancel(3)),
                packet(2000, row(2)),
            ]
        )
        p = cli(raw, SKU)
        self.assertEqual((p.returncode, p.stderr), (0, b""))
        self.assertEqual(
            [json.loads(line) for line in p.stdout.splitlines()],
            [outcome(after=1000), outcome(True, 1, 5000), outcome(True), outcome()],
        )

    def test_cli_does_not_echo_rejected_input_or_continue(self):
        good = packet(0, row())
        for bad in (
            b'{"now": 1, "access_token":"secret"}',
            packet(1, cancel(1)),
            b"\xff",
        ):
            p = cli(b"\n".join([good, bad, packet(1000)]), SKU)
            self.assertEqual((p.returncode, p.stderr), (2, b"hold\n"))
            self.assertEqual(
                [json.loads(x) for x in p.stdout.splitlines()], [outcome(after=1000)]
            )
        for args in ((), ("A", "B"), ("../PRIVATE",)):
            p = cli(good, *args)
            self.assertEqual((p.returncode, p.stdout, p.stderr), (2, b"", b"hold\n"))

    def test_duplicate_keys_numbers_framing_and_size_limits(self):
        r = packet(0, row())
        line = packet(0)
        for bad in (
            b"",
            b"\n",
            r + b"\n\n",
            b"\xef\xbb\xbf" + r,
            r + r,
            b'{"now": 0,' + r[1:],
            r.replace(b'"versionNumber"', b'"versionNumber":"9","versionNumber"'),
            r.replace(str(T).encode(), b"NaN"),
            r.replace(str(T).encode(), b"1e12"),
            line.ljust(65537),
        ):
            with self.assertRaises(ValueError):
                list(bridge.replay(SKU, BytesIO(bad)))
        padded = line.ljust(65535) + b"\n"
        self.assertEqual(sum(1 for _ in bridge.replay(SKU, BytesIO(padded * 128))), 128)
        with self.assertRaises(ValueError):
            list(bridge.replay(SKU, BytesIO(padded * 128 + line)))
