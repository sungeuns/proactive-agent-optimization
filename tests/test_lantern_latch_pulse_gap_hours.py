"""Exercise the offline daily time planner and its command-line contract."""

import json
import subprocess
import sys
import tempfile
import unittest
from itertools import combinations_with_replacement
from pathlib import Path
from random import Random
from unittest.mock import patch

from tools import lantern_latch_pulse_gap_cli as cli
from tools import lantern_latch_pulse_gap_rhythm as rhythm

HEADER = b"row,observed_at,id,before_total,after_total\n"
START = "2025-01-01T00:00:00+09:00"
STOP = "2025-01-02T00:00:00+09:00"
DAY = 86400
ROOT = Path(__file__).resolve().parents[1]


def sheet(when, prices, fee=4):
    return (
        "id,price,shipping,availability,observed_at\n"
        + "".join(
            f"{sku},{v - fee} KRW,KR:::{fee} KRW,in_stock,{when}\n"
            for sku, v in prices.items()
        )
    ).encode("ascii")


def changes(*rows):
    return HEADER + "".join(
        f"{i},{when},{sku},{old} KRW,{new} KRW\n"
        for i, (when, sku, old, new) in enumerate(rows, 1)
    ).encode("ascii")


def appointments(samples, k):
    """Independent two-day scan: look up the next real slot, including tomorrow."""
    clocks = [t % DAY for t in samples]
    best = None
    for h in range(24 // k):
        today = tuple(3600 * hour + 1800 for hour in range(h, 24, 24 // k))
        table = today + (today[0] + DAY,)
        waits = [next(slot for slot in table if slot >= t) - t for t in clocks]
        # Minimize late checks, then the average wait over *all* observations.
        score = (sum(w > 10800 for w in waits), sum(waits), abs(h - 12 // k), h)
        if best is None or score < best[0]:
            best = score, today
    return best[1]


class DailyPlannerTest(unittest.TestCase):
    def test_every_pair_on_and_either_side_of_hourly_slots(self):
        samples = [3600 * h + 1800 + delta for h in range(24) for delta in (-1, 0, 1)]
        for pair in combinations_with_replacement(samples, 2):
            for k in (1, 2, 4):
                self.assertEqual(
                    rhythm.choose(pair, k), appointments(pair, k), (pair, k)
                )

    def test_multiday_history_including_repeats_and_unsorted_samples(self):
        rng = Random(240428)
        for k in (1, 2, 4):
            for n in range(1, 41):
                samples = [rng.randrange(28 * DAY + 1) for _ in range(n)]
                samples.extend([samples[0]] * 3)
                self.assertEqual(
                    rhythm.choose(reversed(samples), k), appointments(samples, k)
                )

    def test_ties_break_by_total_wait_then_midpoint_then_earlier_hour(self):
        for observations, best in (
            ([0, 0], 0),  # 00:30 costs less waiting than 01:30.
            ([0, 12], 12),  # Equal count and wait. Prefer the midpoint.
            ([6, 18], 6),  # The two options are equidistant from the midpoint.
            ([0, 0, 12], 0),  # Do not collapse two changes at the same time.
        ):
            samples = [h * 3600 + 1800 for h in observations]
            self.assertEqual(rhythm.choose(samples, 1), (best * 3600 + 1800,))
        self.assertEqual(rhythm.choose([DAY - 1, DAY + 1800], 1), (1800,))

    def test_no_evidence_uses_midpoint_for_each_daily_limit(self):
        before = sheet(START, {"A": 100})
        after = sheet(STOP, {"A": 100}, fee=7)
        for k, expected in (
            (1, ["12:30"]),
            (2, ["06:30", "18:30"]),
            (4, ["03:30", "09:30", "15:30", "21:30"]),
        ):
            result = rhythm.hours(k, 0, before, HEADER, after)
            self.assertIs(result["fallback"], True)
            self.assertEqual(result["samples"], 0)
            self.assertEqual(result["past_within_3h"], 0)
            self.assertEqual(result["history_seconds"], DAY)
            self.assertEqual(result["daily_kst"], expected)
            self.assertEqual(
                rhythm.choose([], k),
                tuple(int(t[:2]) * 3600 + 1800 for t in expected),
            )

    def test_invalid_clock_and_histories_are_rejected_before_ranking(self):
        before, after = sheet(START, {"A": 100}), sheet(STOP, {"A": 100})
        for k in (True, False, -1, 0, 3, 5, 24, 2.0, "1", None):
            with self.subTest(k=k):
                with self.assertRaises(ValueError):
                    rhythm.choose([], k)
                with self.assertRaises(ValueError):
                    rhythm.hours(k, 0, before, HEADER, after)
        for t in (-1, False, True, 12.0, "12", None):
            with self.subTest(t=t), self.assertRaises(ValueError):
                rhythm.choose([0, t], 1)
        with patch.object(rhythm.journal, "MAX_ROWS", 2):
            self.assertEqual(rhythm.choose(iter([0, 0]), 1), (1800,))
            with self.assertRaises(ValueError):
                rhythm.choose(iter([0, 0, 0]), 1)


class HoursHistoryTest(unittest.TestCase):
    def test_three_hour_deadline_is_inclusive_down_to_the_second(self):
        for stamp, hits in (("09:29:59", 1), ("09:30:00", 2), ("09:30:01", 2)):
            log = changes(
                (f"2025-01-01T{stamp}+09:00", "A", 120, 110),
                ("2025-01-01T12:30:00+09:00", "A", 110, 100),
            )
            d = rhythm.hours(
                1, 2, sheet(START, {"A": 120}), log, sheet(STOP, {"A": 100})
            )
            self.assertEqual(d["samples"], 2)
            self.assertEqual(d["past_within_3h"], hits, stamp)
            if hits == 2:
                self.assertEqual(d["daily_kst"], ["12:30"])

    def test_kst_rollover_and_only_the_last_28_days_open_left_closed_right(self):
        before = sheet("2024-12-31T14:00:00Z", {"A": 140})
        after = sheet("2025-01-29T15:00:00Z", {"A": 100})
        log = changes(
            ("2025-01-01T14:59:59Z", "A", 140, 130),
            ("2025-01-02T00:00:00+09:00", "A", 130, 120),
            ("2025-01-01T15:00:01Z", "A", 120, 110),
            ("2025-01-29T10:00:00-0500", "A", 110, 100),
        )
        report = rhythm.hours(1, 4, before, log, after)
        self.assertEqual(report["through"], "2025-01-30T00:00:00+09:00")
        self.assertEqual(report["history_seconds"], 28 * DAY)
        self.assertEqual(report["daily_kst"], ["00:30"])
        self.assertEqual((report["samples"], report["past_within_3h"]), (2, 2))
        for cap, n in ((130, 0), (120, 0), (110, 1), (100, 1)):
            private = rhythm.hours(1, 4, before, log, after, {"A": cap})
            self.assertEqual(private["samples"], n)
            self.assertEqual(private["fallback"], not n)
        # Even records outside the scoring window must reconcile with the opening file.
        with self.assertRaises(ValueError):
            rhythm.hours(1, 4, before, log.replace(b"140 KRW", b"141 KRW"), after)

    def test_simultaneous_drops_and_private_subset_strict_crossings(self):
        before = sheet(START, {"WATCH": 130, "OTHER": 120})
        after = sheet(STOP, {"OTHER": 100, "WATCH": 80})
        a = "2025-01-01T09:00:00+09:00"
        log = changes(
            (a, "WATCH", 130, 120),
            (a, "OTHER", 120, 100),
            ("2025-01-01T21:30:00+09:00", "WATCH", 120, 100),
            ("2025-01-01T21:31:00+09:00", "WATCH", 100, 80),
        )
        args = (1, 4, before, log, after)
        public = rhythm.hours(*args)
        self.assertEqual(public["basis"], "catalog_drops")
        self.assertEqual(public["samples"], 4)
        self.assertEqual(public["daily_kst"], ["09:30"])
        for cap, at, n in (
            (130, "12:30", 0),
            (120, "09:30", 1),
            (100, "21:30", 1),
            (80, "22:30", 1),
            (79, "12:30", 0),
        ):
            caps = {"WATCH": cap}
            private = rhythm.hours(*args, caps)
            self.assertEqual(caps, {"WATCH": cap})
            self.assertEqual(private["basis"], "private_crossings")
            self.assertEqual(private["daily_kst"], [at])
            self.assertEqual(private["samples"], n)
            self.assertEqual(private["past_within_3h"], n)
            self.assertEqual(private["fallback"], not n)
            self.assertNotIn("WATCH", json.dumps(private))
            self.assertNotIn("OTHER", json.dumps(private))
        self.assertEqual(public, rhythm.hours(*args))

    def test_rises_do_not_count_but_a_return_can_cross_again(self):
        price = {"A": 100}
        log = changes(
            ("2025-01-01T01:00:00Z", "A", 100, 105),
            ("2025-01-01T01:10:00Z", "A", 105, 100),
            ("2025-01-01T01:20:00Z", "A", 100, 102),
            ("2025-01-01T01:30:00Z", "A", 102, 100),
        )
        for limits in (None, {"A": 100}):
            result = rhythm.hours(
                1, 4, sheet(START, price), log, sheet(STOP, price), limits
            )
            self.assertEqual(result["samples"], 2)
            self.assertEqual(result["daily_kst"], ["10:30"])
            self.assertEqual(result["past_within_3h"], 2)

    def test_reject_bad_limits_or_malformed_evidence_even_for_unwatched_rows(self):
        rows = list(cli.examples())
        raw = cli.example_changes()
        caps = {"BOOK": 100000}
        for bad in (
            [],
            {},
            True,
            {"MISSING": 1},
            {"book": 1},
            {"BOOK": 0},
            {"BOOK": 10**12},
            {"BOOK": True},
            {"BOOK": "100000"},
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                rhythm.hours(1, 6, rows[0], raw, rows[-1], bad)
        for count in (True, 6.0, 5, 7, -1, "6"):
            with self.subTest(count=count), self.assertRaises(ValueError):
                rhythm.hours(1, count, rows[0], raw, rows[-1], caps)
        for bad in (
            raw.replace(b"row,", b"stamp,"),
            raw.replace(b",TEA,110000", b",TEA,109999"),
            raw.replace(b",TEA,", b",OTHER,"),
            raw.replace(b"2025-01-05", b"2025-01-06"),
            raw.replace(b"2025-01-02", b"2025-01-01"),
            raw.replace(b"\n4,", b"\n5,"),
            raw.rsplit(b"\n", 2)[0],
            raw + b"\xff",
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                rhythm.hours(1, 6, rows[0], bad, rows[-1], caps)
        with self.assertRaises(ValueError):
            rhythm.hours(1, 6, rows[0], raw, rows[-2], caps)


class HoursCommandTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.start = self.root / "day1.csv"
        self.end = self.root / "day5.csv"
        self.journal = self.root / "changes.csv"
        self.budgets = self.root / "private-limits.json"
        self.start.write_bytes(next(cli.examples()))
        self.end.write_bytes(list(cli.examples())[-1])
        self.journal.write_bytes(cli.example_changes())
        self.files = (self.start, self.journal, self.end)

    def invoke(self, *args, reject=False):
        result = subprocess.run(
            [
                sys.executable,
                "-B",
                "-S",
                "-m",
                "tools.lantern_latch_pulse_gap_cli",
                *args,
            ],
            cwd=ROOT,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=10,
            check=False,
        )
        if reject:
            self.assertEqual(result.returncode, 2)
            self.assertEqual(result.stdout, b"")
            self.assertEqual(
                result.stderr, b"Hold this input. Check the source, range and device.\n"
            )
            return
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, b"")
        self.assertEqual(result.stdout.count(b"\n"), 1)
        report = json.loads(result.stdout)
        for k in ("sent", "may_display", "scheduled"):
            self.assertIs(report[k], False)
        return report

    def test_demo_matches_public_files_and_has_no_device_side_effects(self):
        expected = {
            "status": "hours",
            "basis": "catalog_drops",
            "through": "2025-01-05T09:00:00+09:00",
            "history_seconds": 4 * DAY,
            "samples": 4,
            "past_within_3h": 4,
            "fallback": False,
            "daily_kst": ["09:30"],
            "scheduled": False,
            "sent": False,
            "may_display": False,
        }
        self.assertEqual(self.invoke("hours-demo"), expected)
        for k, schedule in (
            ("1", ["09:30"]),
            ("2", ["09:30", "21:30"]),
            ("4", ["03:30", "09:30", "15:30", "21:30"]),
        ):
            self.assertEqual(
                self.invoke("hours", k, "6", *self.files),
                expected | {"daily_kst": schedule},
            )
        self.assertEqual(set(self.root.iterdir()), set(self.files))

    def test_private_output_omits_budget_path_product_and_values(self):
        self.budgets.write_bytes(b'{"BOOK":101357}')
        before = {file: file.read_bytes() for file in self.root.iterdir()}
        report = self.invoke("hours", "1", "6", *self.files, "--budgets", self.budgets)
        self.assertEqual(report["basis"], "private_crossings")
        self.assertEqual(report["samples"], 1)
        self.assertEqual(report["past_within_3h"], 1)
        self.assertNotRegex(json.dumps(report), r"BOOK|101357|private-limits|[.]csv")
        self.assertEqual(
            before, {file: file.read_bytes() for file in self.root.iterdir()}
        )
        self.budgets.write_bytes(b'{"BOOK":110000}')
        fallback = self.invoke(
            "hours", "1", "6", *self.files, "--budgets", self.budgets
        )
        self.assertTrue(fallback["fallback"])
        self.assertEqual(fallback["daily_kst"], ["12:30"])

    def test_command_refuses_invalid_daily_limits_counts_journal_and_private_data(self):
        for k, count in (("0", "6"), ("3", "6"), ("01", "6"), ("1", "06"), ("1", "5")):
            self.invoke("hours", k, count, *self.files, reject=True)
        for bad in (
            b"null",
            b"{}",
            b'{"BOOK":101357,"BOOK":101358}',
            b'{"PRIVATE_SKU":101357}',
            b"\xff",
        ):
            self.budgets.write_bytes(bad)
            self.invoke(
                "hours", "1", "6", *self.files, "--budgets", self.budgets, reject=True
            )
        self.journal.write_bytes(
            cli.example_changes().replace(b",MUG,", b",PRIVATE_SKU,")
        )
        self.invoke("hours", "2", "6", *self.files, reject=True)
