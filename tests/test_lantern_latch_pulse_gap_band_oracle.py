"""Chronological oracle for seller-public rows, local schedules and paired hits."""

import json
import subprocess
import sys
import unittest
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from itertools import product
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory

from optional import lantern_latch_pulse_gap_band_kit as kit
from tools import lantern_latch_pulse_gap_band as band
from tools import lantern_latch_pulse_gap_band_cli as cli

WEEK = 7 * 86400
START = datetime.fromisoformat("2024-01-01T00:00:00+09:00")
# Deliberately distinct SKU order, thresholds, non-round totals and shipping.
INITIAL = {"Zed": 1091, "cup": 1379, "B_12": 1029, "apple": 2001}
KEYS = sorted(INITIAL)
SETTINGS = {
    "previous": (60, 0, 14),
    "instant": (0, 600, 56),
    "hour": (60, 600, 56),
    "long": (170, 600, 56),
    "limited": (170, 600, 14),
    "late": (170, 3600, 56),
}
FLAGS = {"scheduled": False, "may_display": False, "sent": False}


def threshold(sku, pct):
    # Floor of the remaining amount, including fractional discount rounding.
    return INITIAL[sku] - (INITIAL[sku] * pct + 99) // 100


def prices(shallow, deep):
    return {sku: (threshold(sku, deep), threshold(sku, shallow)) for sku in KEYS}


def generated(weeks, shallow, deep, seed):
    rng = Random(seed)
    bounds = prices(shallow, deep)
    choices = {
        sku: (lo - 1, lo, lo + 1, hi - 1, hi, hi + 1, (lo + hi) // 2, INITIAL[sku] + 5)
        for sku, (lo, hi) in bounds.items()
    }
    current = INITIAL.copy()
    records = []
    for week in range(weeks):
        times = {
            1,
            2,
            600,
            1800,
            3601,
            10201,
            10801,
            WEEK - 10800,
            WEEK - 600,
            WEEK - 1,
            WEEK,
        }
        times.update(rng.sample(range(1, WEEK + 1), 135))
        for t in sorted(times):
            for sku in rng.sample(KEYS, rng.randint(1, 3)):
                amount = rng.choice([x for x in choices[sku] if x != current[sku]])
                records.append((t + week * WEEK, sku, amount))
                current[sku] = amount
    return records


def inputs(weeks, edits):
    def stamp(t):
        value = START + timedelta(seconds=t)
        if t % 2:
            value = value.astimezone(timezone.utc)
        return value.isoformat()

    def sheet(t):
        return (
            "id,price,shipping,availability,observed_at\n"
            + "".join(
                f"{sku},{amount - 3} KRW,KR:::3 KRW,in_stock,{stamp(t)}\n"
                for sku, amount in current.items()
            )
        ).encode()

    current = INITIAL.copy()
    first = sheet(0)
    rows = ["row,observed_at,id,before_total,after_total\n"]
    for i, (t, sku, price) in enumerate(edits, 1):
        rows.append(f"{i},{stamp(t)},{sku},{current[sku]} KRW,{price} KRW\n")
        current[sku] = price
    return len(edits), first, "".join(rows).encode(), sheet(weeks * WEEK)


class Oracle:
    """Compare latest live entry IDs at read time without building intervals."""

    def __init__(self, weeks, edits, shallow, deep, caps):
        self.weeks = weeks
        self.bounds = prices(shallow, deep)
        self.caps = caps
        self.entries = set()
        self.edits = defaultdict(list)
        self.full = []
        self.band = []
        current = INITIAL.copy()
        for t, sku, new in edits:
            old, current[sku] = current[sku], new
            self.edits[t].append((sku, new))
            if new >= old:
                continue
            row = [t, KEYS.index(sku), old, new]
            self.full.append(row)
            if new <= caps.get(sku, 0) < old:
                self.entries.add((t, sku))
            lo, hi = self.bounds[sku]
            if any(new <= v < old for v in range(lo, hi + 1)):
                self.band.append(row)

    def schedule(self, records, wait, delay, limit):
        publications = skipped = 0
        visits = []
        for i in range(self.weeks):
            start, stop = i * WEEK, (i + 1) * WEEK
            groups = defaultdict(set)
            for t, index, _, _ in records:
                if start < t <= stop:
                    groups[t].add((t, KEYS[index]))
            times = sorted(groups)
            arrivals = []
            while times:
                due = times[0] + wait * 60
                bundle = set()
                while times and times[0] <= due:
                    bundle.update(groups[times.pop(0)])
                publications += 1
                if due + delay < stop and self.entries.intersection(bundle):
                    arrivals.append(due + delay)
            skipped += len(arrivals[limit:])
            visits.extend(arrivals[:limit])
            visits.append(stop)
        return visits, publications, skipped

    def observe(self, visits):
        # All changes at a given second happen before checking prices.
        active, found = {}, {}
        checks = set(visits)
        for t in sorted(checks | self.edits.keys()):
            for sku, price in self.edits[t]:
                if (t, sku) in self.entries:
                    active[sku] = t
                elif price > self.caps.get(sku, 0):
                    active.pop(sku, None)
            if t in checks:
                for sku, start in active.items():
                    found.setdefault((start, sku), t - start)
            if t % WEEK == 0:
                active.clear()
        return {entry for entry, lag in found.items() if lag <= 10800}, len(found)

    def replay(self):
        clocks = {}
        for name, stride in (("hourly", 3600), ("three", 10800)):
            clock = []
            for w in range(self.weeks):
                clock.extend(w * WEEK + t for t in range(1800, WEEK, stride))
                clock.append((w + 1) * WEEK)
            clocks[name] = (clock, 0, 0, 0)
        for channel, records in (("full", self.full), ("band", self.band)):
            for key, setting in SETTINGS.items():
                if key == "previous" and channel == "band":
                    continue
                clocks[channel + "_" + key] = (
                    *self.schedule(records, *setting),
                    len(records),
                )
        observed = {k: self.observe(visits) for k, (visits, *_) in clocks.items()}
        arms = {}
        for name, (visits, sent, skipped, frames) in clocks.items():
            quick, total = observed[name]
            arms[name] = {
                "requests": len(visits),
                "sent": sent,
                "skipped": skipped,
                "frames": frames,
                "operations": len(visits) + sent,
                "within3h": len(quick),
                "late": total - len(quick),
                "missed": len(self.entries) - total,
                "paired_hourly": len(quick & observed["hourly"][0]),
                "paired_three": len(quick & observed["three"][0]),
            }
        return {
            "status": "replay",
            "weeks": self.weeks,
            "episodes": len(self.entries),
            "arms": arms,
            **FLAGS,
        }

    def review(self, wait, delay, limit):
        reads, published, skipped = self.schedule(self.band, wait, delay, limit)
        return {
            "status": "review",
            "read_seconds": reads,
            "extra_checks": len(reads) - self.weeks,
            "requests": len(reads),
            "publications": published,
            "skipped": skipped,
            "operations": len(reads) + published,
            "weeks": self.weeks,
            "wait_minutes": wait,
            "delay_seconds": delay,
            "limit": limit,
            **FLAGS,
        }


class PublicReplay(unittest.TestCase):
    def test_every_supported_delay_with_week_cutoff(self):
        # Keep all integer-second delays affordable by exercising the scheduler
        # directly. Generated files below also drive review at the boundaries.
        events = [(1, False), (101, True), (WEEK - 43200, True)]
        for wait in (0, 60, 170):
            first = (1 if wait else 101) + 60 * wait
            second = WEEK - 43200 + 60 * wait
            for delay in range(86401):
                visits = [first + delay]
                if second + delay < WEEK:
                    visits.append(second + delay)
                visits.append(WEEK)
                actual = band.fit.schedule(events, wait, delay)
                if actual != (visits, 2 if wait else 3, 0):
                    self.fail((wait, delay, visits, actual))

    def test_exhaustive_threshold_membership_and_integer_rounding(self):
        for old, new, lo, hi in product(range(1, 10), repeat=4):
            if lo <= hi:
                self.assertEqual(
                    band.intersects(old, new, lo, hi),
                    any(new <= v < old for v in range(lo, hi + 1)),
                )
        for sku in KEYS:
            for low in range(100):
                for high in range(low, 100):
                    self.assertEqual(
                        band.range_pct(INITIAL[sku], low, high),
                        (threshold(sku, high), threshold(sku, low)),
                    )

    def test_generated_ledger_all_channels_all_fields(self):
        for weeks, shallow, deep in (
            (1, 0, 0),
            (1, 2, 99),
            (5, 4, 6),
            (5, 11, 11),
            (5, 0, 45),
        ):
            edits = generated(weeks, shallow, deep, 17 + deep)
            files = inputs(weeks, edits)
            published = cli.publish(*files, shallow, deep)
            limits = prices(shallow, deep)
            for caps in (
                {"cup": limits["cup"][1]},
                {
                    "apple": limits["apple"][0],
                    "B_12": limits["B_12"][1],
                    "Zed": sum(limits["Zed"]) // 2,
                },
            ):
                oracle = Oracle(weeks, edits, shallow, deep, caps)
                with self.subTest(weeks=weeks, shallow=shallow, deep=deep, caps=caps):
                    self.assertEqual(json.loads(published)["doc"]["rows"], oracle.band)
                    self.assertEqual(
                        cli.replay(*files, caps, shallow, deep), oracle.replay()
                    )
                    for key, setting in SETTINGS.items():
                        if key == "previous":
                            continue
                        self.assertEqual(
                            cli.review(files[1], published, caps, *setting),
                            oracle.review(*setting),
                        )

    def test_delay_edges_and_weekly_limits(self):
        edits = []
        for w in range(5):
            for t in range(1, WEEK - 5000, 6000):
                edits.extend(
                    [(w * WEEK + t, "cup", 1299), (w * WEEK + t + 5000, "cup", 1379)]
                )
        caps = {"cup": 1310}
        files = inputs(5, edits)
        public = cli.publish(*files)
        oracle = Oracle(5, edits, 4, 6, caps)
        for setting in product(
            (0, 60, 170), (0, 1, 599, 600, 601, 3600, 10800, 10801, 86400), (14, 28, 56)
        ):
            self.assertEqual(
                cli.review(files[1], public, caps, *setting), oracle.review(*setting)
            )
        self.assertEqual(cli.replay(*files, caps), oracle.replay())

    def test_filter_can_lose_an_opportunity_even_if_private_entry_is_present(self):
        # Excluding the unrelated, tiny drop moves the one-hour packet later.
        edits = [(1, "apple", 2000), (50, "cup", 1300), (4202, "cup", 1379)]
        files = inputs(1, edits)
        caps = {"cup": 1310}
        result = cli.replay(*files, caps)
        self.assertEqual(result, Oracle(1, edits, 4, 6, caps).replay())
        self.assertEqual(result["arms"]["full_hour"]["within3h"], 1)
        self.assertEqual(result["arms"]["band_hour"]["missed"], 1)
        self.assertEqual(
            cli.review(files[1], cli.publish(*files), caps, 60)["read_seconds"],
            [4250, WEEK],
        )

    def test_same_price_reentry_at_arrival_and_week_close(self):
        caps = {"cup": 1310}
        edits = [
            (1, "cup", 1300),
            (2, "cup", 1379),
            (10801, "cup", 1300),
            (WEEK - 1, "cup", 1379),
            (WEEK, "cup", 1300),
            (WEEK + 1, "cup", 1299),
            (2 * WEEK, "cup", 1379),
            (5 * WEEK, "cup", 1299),
        ]
        files = inputs(5, edits)
        result = cli.replay(*files, caps)
        self.assertEqual(result, Oracle(5, edits, 4, 6, caps).replay())
        self.assertEqual(result["episodes"], 4)
        self.assertEqual(result["arms"]["band_long"]["within3h"], 3)
        self.assertEqual(result["arms"]["band_long"]["missed"], 1)


class IsolatedArchive(unittest.TestCase):
    def test_generated_seller_to_receiver_end_to_end(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / kit.NAME).write_bytes(kit.build())

            def command(*args):
                process = subprocess.run(
                    [sys.executable, "-I", "-B", "-S", kit.NAME, *map(str, args)],
                    cwd=root,
                    capture_output=True,
                    timeout=15,
                    check=True,
                )
                self.assertEqual(process.stderr, b"")
                return json.loads(process.stdout), process.stdout

            for weeks, shallow, deep in ((1, 0, 3), (5, 9, 21)):
                edits = generated(weeks, shallow, deep, 304 + weeks)
                n, first, changes, last = inputs(weeks, edits)
                caps = {
                    "apple": threshold("apple", deep),
                    "B_12": threshold("B_12", shallow),
                }
                oracle = Oracle(weeks, edits, shallow, deep, caps)
                (root / "initial.csv").write_bytes(first)
                (root / "ledger.csv").write_bytes(changes)
                (root / "final.csv").write_bytes(last)
                (root / "private.json").write_text(json.dumps(caps))
                files = (n, "initial.csv", "ledger.csv", "final.csv")
                settings = ("--min-pct", shallow, "--max-pct", deep)
                published, wire = command("publish", *files, *settings)
                self.assertEqual(published["doc"]["rows"], oracle.band)
                self.assertEqual(published["doc"]["weeks"], weeks)
                self.assertNotIn(b"apple", wire)
                self.assertNotIn(b"B_12", wire)
                expected, _ = command("replay", *files, "private.json", *settings)
                self.assertEqual(expected, oracle.replay())
                (root / "signals.json").write_bytes(wire)
                # Device-only reviews have neither the ledger nor the closing file.
                (root / "ledger.csv").unlink()
                (root / "final.csv").unlink()
                for wait, delay, limit in ((0, 0, 14), (60, 86400, 28), (170, 600, 56)):
                    observed, _ = command(
                        "review",
                        "initial.csv",
                        "signals.json",
                        "private.json",
                        "--wait",
                        wait,
                        "--delay",
                        delay,
                        "--limit",
                        limit,
                    )
                    self.assertEqual(observed, oracle.review(wait, delay, limit))
