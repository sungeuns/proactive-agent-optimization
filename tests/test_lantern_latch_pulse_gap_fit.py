"""Independent chronological replay for the local five-week subscription choice."""

import json
import unittest
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from random import Random

from tools import lantern_latch_pulse_gap_fit as fit

DAY, WEEK = 86400, 604800
START = datetime.fromisoformat("2025-03-03T00:00:00+09:00")
A, B, OTHER = "watch_A", "watch_B", "unrelated"
INITIAL = {A: 120, B: 140, OTHER: 180}
CAPS = {A: 100, B: 110}


def files(edits, start=0, stop=5 * WEEK, utc=False):
    """Two full observations with nonzero shipping, plus a totals ledger."""
    prices = INITIAL.copy()

    def stamp(t):
        value = START + timedelta(seconds=t)
        return (value.astimezone(timezone.utc) if utc else value).isoformat()

    def catalog(t):
        return (
            "id,price,shipping,availability,observed_at\n"
            + "".join(
                f"{sku},{amount - 7} KRW,KR:::7 KRW,in_stock,{stamp(t)}\n"
                for sku, amount in prices.items()
            )
        ).encode()

    opening = catalog(start)
    journal = ["row,observed_at,id,before_total,after_total\n"]
    for i, (t, sku, new) in enumerate(edits, 1):
        journal.append(f"{i},{stamp(t)},{sku},{prices[sku]} KRW,{new} KRW\n")
        prices[sku] = new
    return len(edits), opening, "".join(journal).encode(), catalog(stop)


def reference(edits, delay, limit):
    """Sweep actual edit and read times. Never construct eligibility intervals."""
    prices = INITIAL.copy()
    periods = []
    for w in range(5):
        by_time = defaultdict(list)
        drops = []
        entries = set()
        for t, sku, new in edits:
            if not w * WEEK < t <= (w + 1) * WEEK:
                continue
            local = t - w * WEEK
            old, prices[sku] = prices[sku], new
            by_time[local].append((sku, new))
            if new < old:
                drops.append((local, sku))
                if new <= CAPS.get(sku, 0) < old:
                    entries.add((local, sku))
        reads = {
            "hourly": (list(range(1800, WEEK, 3600)) + [WEEK], 0, 0),
            "three": (list(range(1800, WEEK, 10800)) + [WEEK], 0, 0),
        }
        for wait in (0, 15, 60, 120):
            queue = drops.copy()
            calls = []
            packets = 0
            while queue:
                deadline = min(WEEK, queue[0][0] + wait * 60)
                block = [event for event in queue if event[0] <= deadline]
                del queue[: len(block)]
                packets += 1
                if entries.intersection(block) and deadline + delay < WEEK:
                    calls.append(deadline + delay)
            reads[f"m{wait}"] = (calls[:limit] + [WEEK], packets, len(calls[limit:]))
        snapshots = defaultdict(list)
        for name, (times, _, _) in reads.items():
            for t in times:
                snapshots[t].append(name)
        active = {}
        found = {name: {} for name in reads}
        for t in sorted(set(by_time) | set(snapshots)):
            for sku, new in by_time[t]:
                if (t, sku) in entries:
                    active[sku] = t
                elif new > CAPS.get(sku, 0):
                    active.pop(sku, None)
            for name in snapshots[t]:
                for sku, origin in active.items():
                    found[name].setdefault((origin, sku), t - origin)
        quick = {
            name: {key for key, lag in hits.items() if lag <= 10800}
            for name, hits in found.items()
        }
        arms = {}
        for name, (times, sent, skipped) in reads.items():
            arms[name] = {
                "requests": len(times),
                "sent": sent,
                "operations": len(times) + sent,
                "within3h": len(quick[name]),
                "late": len(found[name]) - len(quick[name]),
                "missed": len(entries) - len(found[name]),
                "paired_hourly": len(quick[name] & quick["hourly"]),
                "paired_three": len(quick[name] & quick["three"]),
                "skipped": skipped,
            }
        periods.append({"episodes": len(entries), "signals": len(drops), "arms": arms})
    return periods


class Schedule(unittest.TestCase):
    def test_unwatched_starts_nonresetting_timer_inclusive_and_week_end(self):
        drops = [
            (1, False),
            (1800, False),
            (3601, True),
            (3602, True),
            (3602, True),
            (WEEK - 1, True),
        ]
        self.assertEqual(fit.schedule(drops, 60, 10), ([3611, 7212, WEEK], 3, 0))
        self.assertEqual(
            fit.schedule(drops, 0, 0), ([3601, 3602, WEEK - 1, WEEK], 5, 0)
        )
        self.assertEqual(fit.schedule([(WEEK - 10, True)], 0, 10), ([WEEK], 1, 0))
        self.assertEqual(fit.schedule([(WEEK, True)], 120, DAY), ([WEEK], 1, 0))
        self.assertEqual(fit.schedule([], 15, 0), ([WEEK], 0, 0))

    def test_expiry_precedes_check_and_three_hours_is_inclusive(self):
        self.assertEqual(fit.outcome(1, 10802, [10801]), "within3h")
        self.assertEqual(fit.outcome(1, 10803, [10802]), "late")
        self.assertEqual(fit.outcome(1, 10801, [10801]), "missed")
        self.assertEqual(fit.outcome(WEEK, WEEK + 1, [WEEK]), "within3h")

    def test_equal_counts_can_share_zero_timely_intervals(self):
        row = fit.week([(1, True), (1799, True)], [(1, 160), (1799, 1801)], 120)["arms"]
        for arm in ("hourly", "three", "m0"):
            self.assertEqual(row[arm]["within3h"], 1)
        self.assertEqual(row["m0"]["paired_hourly"], 0)
        self.assertEqual(row["m0"]["paired_three"], 0)

    def test_order_and_count_checks(self):
        for data in ([(0, False)], [(WEEK + 1, False)], [(2, False), (1, True)]):
            with self.assertRaises(ValueError):
                fit.schedule(data, 60, 0)
        with self.assertRaises(ValueError):
            fit.week([(1, True)], [], 0)
        with self.assertRaises(ValueError):
            list(fit.periods([(5 * WEEK + 1, A, 120, 100)], CAPS, 0))
        for n in (0, 3, 5):
            with self.assertRaises(ValueError):
                fit.decide([fit.week([], [], 0)] * n)


class Selection(unittest.TestCase):
    @staticmethod
    def example():
        return {
            "arms": {
                "hourly": {"within3h": 20, "missed": 3},
                "three": {"operations": 228},
                **{
                    f"m{w}": {"operations": 227, "missed": 3, "paired_hourly": 19}
                    for w in (0, 15, 60, 120)
                },
            }
        }

    def test_gate_equality_and_failure_priority(self):
        doc = self.example()
        m = doc["arms"]["m60"]
        self.assertEqual(fit.reason(doc), "pilot")
        m["operations"] = 228
        self.assertEqual(fit.reason(doc), "volume")
        m["missed"] = 4
        self.assertEqual(fit.reason(doc), "missed")
        m["paired_hourly"] = 18
        self.assertEqual(fit.reason(doc), "timing")
        doc["arms"]["hourly"]["within3h"] = 0
        self.assertEqual(fit.reason(doc), "empty")
        self.assertEqual(fit.option(doc), "three")

    def test_eligible_options_rank_volume_then_intersection_then_misses_then_wait(self):
        doc = self.example()
        a = doc["arms"]
        self.assertEqual(fit.option(doc), "m0")
        a["m15"]["missed"] = 2
        self.assertEqual(fit.option(doc), "m15")
        a["m120"]["paired_hourly"] = 20
        self.assertEqual(fit.option(doc), "m120")
        a["m60"]["operations"] = 226
        self.assertEqual(fit.option(doc), "m60")
        a["m60"]["paired_hourly"] = 18
        self.assertEqual(fit.option(doc), "m120")
        for name in ("m0", "m15", "m60", "m120"):
            a[name]["operations"] = 228
        self.assertEqual(fit.option(doc), "hourly")


class FiveWeekLedger(unittest.TestCase):
    def cross_check(self, edits, delay=0, limit=14, utc=False):
        expected = reference(edits, delay, limit)
        count, opening, raw, closing = files(edits, utc=utc)
        result = fit.fit(count, opening, raw, closing, CAPS.copy(), delay, limit)
        periods = list(
            fit.periods(fit.changes(raw, int(START.timestamp())), CAPS, delay, limit)
        )
        self.assertEqual(periods, expected)
        self.assertEqual(result["evaluation"], expected[-1])
        for key in ("episodes", "signals"):
            self.assertEqual(result["training"][key], sum(x[key] for x in expected[:4]))
        for name, values in result["training"]["arms"].items():
            for key, val in values.items():
                self.assertEqual(val, sum(x["arms"][name][key] for x in expected[:4]))
        self.assertEqual(result["status"], "fit")
        self.assertEqual(result["delay_seconds"], delay)
        self.assertEqual(result["limit"], limit)
        for key in ("scheduled", "sent", "may_display"):
            self.assertIs(result[key], False)
        for private in (*INITIAL, "KRW", "caps", "observed_at"):
            self.assertNotIn(private, json.dumps(result))
        return result

    def test_empty_four_weeks_and_opposing_test_evidence(self):
        cold = self.cross_check([(4 * WEEK + 1, B, 105)])
        self.assertEqual(cold["reason"], "empty")
        self.assertEqual(cold["selected"], "hourly")
        self.assertEqual(cold["quiet_alternative"], "three")
        self.assertEqual(cold["option"], "three")
        self.assertEqual(cold["observed_reason"], "pilot")
        self.assertEqual(cold["training"]["arms"]["three"]["requests"], 228)

    def test_no_lookahead_when_last_week_and_closing_prices_change(self):
        warm = [(w * WEEK + 1, A, 100) for w in range(4)]
        warm = sorted(warm + [(w * WEEK + 7200, A, 119) for w in range(4)])
        one = self.cross_check(warm)
        two = self.cross_check(
            warm
            + [(4 * WEEK + 1, B, 110), (4 * WEEK + 1801, B, 140), (5 * WEEK, A, 99)]
        )
        self.assertEqual(one["reason"], "pilot")
        self.assertEqual(one["selected"], "m60")
        self.assertEqual(one["option"], "m0")
        for key in ("reason", "selected", "option", "quiet_alternative", "training"):
            self.assertEqual(one[key], two[key])
        self.assertEqual(one["observed_reason"], "empty")
        self.assertEqual(two["observed_reason"], "timing")
        self.assertNotEqual(one["evaluation"], two["evaluation"])

    def test_a_short_window_in_training_prefers_earlier_publisher(self):
        data = [(1, A, 100), (1801, A, 120)]
        result = self.cross_check(data)
        self.assertEqual(result["selected"], "hourly")
        self.assertEqual(result["quiet_alternative"], "hourly")
        self.assertEqual(result["option"], "m0")
        self.assertEqual(result["reason"], "timing")
        self.assertEqual(self.cross_check(data, delay=1801)["option"], "hourly")

    def test_cutoff_continuity_and_same_second_close(self):
        edits = [
            (1, A, 100),
            (WEEK, A, 120),
            (2 * WEEK, A, 99),
            (2 * WEEK + 1, A, 95),
            (4 * WEEK, B, 110),
            (4 * WEEK + 1, B, 109),
            (4 * WEEK + 2, OTHER, 150),
            (4 * WEEK + 3, A, 102),
            (4 * WEEK + 4, A, 100),
            (4 * WEEK + 5, A, 99),
            (4 * WEEK + 6, A, 130),
            (5 * WEEK, A, 100),
        ]
        for delay in (0, 1, 600, 3600, 10800, 10801, DAY):
            local = self.cross_check(edits, delay)
            self.assertEqual(local, self.cross_check(edits, delay, utc=True))
            self.assertEqual(local["training"]["episodes"], 3)
            self.assertEqual(local["evaluation"]["episodes"], 2)
            self.assertEqual(local["evaluation"]["signals"], 5)
            self.assertEqual(local["evaluation"]["arms"]["hourly"]["missed"], 1)

    def test_budget_resets_and_counts_all_sent_after_exhaustion(self):
        edits = []
        for week in range(5):
            for j in range(64):
                t = week * WEEK + 1 + j * 8500
                edits.extend(
                    [(t, A, 100), (t, B, 109), (t + 8000, A, 120), (t + 8000, B, 140)]
                )
        for limit in (14, 28, 56):
            result = self.cross_check(edits, limit=limit)
            for name in ("m0", "m15", "m60", "m120"):
                row = result["evaluation"]["arms"][name]
                self.assertEqual(row["requests"], limit + 1)
                self.assertEqual(row["skipped"], 64 - limit)
                self.assertEqual(row["sent"], 64)
                self.assertEqual(row["within3h"], 2 * limit)
                self.assertEqual(row["missed"], 2 * (64 - limit))
                self.assertEqual(
                    result["training"]["arms"][name]["skipped"], 4 * (64 - limit)
                )

    def test_dense_reentries_and_expired_bundles_vs_chronological_observer(self):
        rng = Random(607)
        edits = []
        prices = INITIAL.copy()
        for t in sorted(rng.sample(range(1, 5 * WEEK + 1), 620)):
            for sku in rng.sample(list(INITIAL), rng.randint(1, 2)):
                amount = rng.choice(
                    [
                        p
                        for p in (79, 95, 100, 101, 110, 111, 120, 145)
                        if p != prices[sku]
                    ]
                )
                prices[sku] = amount
                edits.append((t, sku, amount))
        for delay, limit in ((0, 14), (600, 28), (3600, 56), (DAY, 14)):
            self.cross_check(edits, delay, limit)

    def test_reject_non_integral_or_unapproved_limits_and_offsets(self):
        ledger = files([])
        for delay in (-1, True, 0.0, DAY + 1):
            with self.subTest(delay=delay), self.assertRaises(ValueError):
                fit.fit(*ledger, CAPS, delay)
        for limit in (0, 13, 15, 55, 57, True, 14.0):
            with self.subTest(limit=limit), self.assertRaises(ValueError):
                fit.fit(*ledger, CAPS, limit=limit)
        for caps in (
            {},
            {A: True},
            {A: 0},
            {A: 10**12},
            {"unknown": 10},
            {A: 90, A.lower(): 90},
        ):
            with self.subTest(caps=caps), self.assertRaises(ValueError):
                fit.fit(*ledger, caps)
        for start, stop in (
            (0, 5 * WEEK - 1),
            (0, 5 * WEEK + 1),
            (1, 5 * WEEK + 1),
            (9 * 3600, 5 * WEEK + 9 * 3600),
        ):
            with self.subTest(start=start, stop=stop), self.assertRaises(ValueError):
                fit.fit(*files([], start, stop), CAPS)

    def test_bad_journals_and_snapshot_disagreements_fail_closed(self):
        n, opening, raw, closing = files([(10, A, 100), (20, A, 120)])
        broken = [
            (n - 1, opening, raw, closing),
            (n, opening, raw.splitlines(keepends=True)[0], closing),
            (n, opening, raw.replace(b"120 KRW", b"121 KRW", 1), closing),
            (n, opening, raw.replace(b"before_total", b"wrong"), closing),
            (n, opening, raw.replace(b"\n2,", b"\n3,"), closing),
            (n, opening, raw.replace(b"00:00:10+", b"00:00:10.1+"), closing),
            (n, opening, raw, closing.replace(b"113 KRW", b"112 KRW")),
            (n, opening, raw, closing.replace(b"in_stock", b"out_of_stock")),
            (n, opening, raw, closing.replace(A.encode(), b"changed")),
            files([(0, A, 99)]),
            files([(5 * WEEK + 1, A, 99)]),
            files([(10, A, 100), (9, A, 119)]),
            files([(10, A, 100), (10, A, 119)]),
        ]
        for i, case in enumerate(broken):
            with self.subTest(i=i), self.assertRaises(ValueError):
                fit.fit(*case, CAPS)
