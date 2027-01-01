"""Compare the optimized minute masks with a literal per-device query schedule."""

from bisect import bisect_right
from collections import Counter
from copy import deepcopy
from random import Random
from unittest import TestCase
from unittest.mock import patch

from optional import catch_share_grid as g


def literal(rows, wake, cut, offsets, registrations):
    moments = [t for t, _ in rows]

    def price(t):
        return rows[bisect_right(moments, t) - 1][1]

    bookings = {wake + d for d in offsets if d in registrations}
    devices = []
    for d in offsets:
        at = wake + d
        seq = g.cross.enroll(rows, moments, at)
        if isinstance(seq, str):
            continue
        cap = price(at - g.DAY) - cut
        amount = price(at)
        truth = amount <= cap < max(price(t) for t in range(at - 180, at + 1))
        devices.append((at, cap, amount, truth))
    n = len(devices)
    visits = {d[0] for d in devices}
    result = [
        n,
        sum(v[-1] for v in devices),
        len(bookings),
        n * 2,
        len(visits),
        len(visits | bookings),
        0,
        0,
        0,
        0,
    ]
    for step in g.STEPS:
        requests = []
        lost = extra = shared_lost = shared_extra = 0
        for at, cap, amount, truth in devices:
            observed = False
            for t in range(at - 180, at, step):
                requests.append(t)
                if price(t) > cap:
                    observed = True
                    break
            requests.append(at)
            if observed and amount <= cap:
                extra += not truth
            else:
                lost += truth
        unique = set(requests)
        cached = unique | bookings
        for at, cap, amount, truth in devices:
            old = max(price(t) for t in cached if at - 180 <= t <= at)
            if amount <= cap < old:
                shared_extra += not truth
            else:
                shared_lost += truth
        result.extend(
            (
                len(requests) + n,
                len(unique),
                len(cached),
                lost,
                shared_lost,
                extra,
                shared_extra,
            )
        )
    return result


def fast(rows, wake, cut, offsets, registrations):
    moments = [t for t, _ in rows]
    _, columns = g.views(g.signature(rows, moments, wake))
    bits = sum(1 << (g.SPAN + d) for d in registrations)
    records = dict(zip(g.OFFSETS, columns[g.CUTS.index(cut)], strict=True))
    return g.measure(offsets, records, bits)


class CheckSharing(TestCase):
    def test_literal_cases(self):
        rows = [
            (-1440, 1999),
            (-1425, 1930),
            (-1360, 2000),
            (-171, 1990),
            (-65, 2110),
            (-64, 1950),
            (-1, 1960),
            (5, 2100),
            (17, 1810),
            (98, 1790),
        ]
        for offsets in g.CASES.values():
            for cut in (0, 20):
                book = {i for i in offsets if i % 3}
                self.assertEqual(
                    fast(rows, 0, cut, offsets, book),
                    literal(rows, 0, cut, offsets, book),
                )

    def test_age_interruptions_and_consistent_clock_shifts(self):
        rng = Random(526)
        for i in range(56):
            wake = rng.randint(120000, 170000)
            stamps = sorted(rng.sample(range(-1450, 170), rng.randrange(16)))
            stamps.insert(0, -g.DAY - g.WARMUP + rng.randrange(-1, 119))
            rows = [
                (wake + t, rng.choice([None, 1860, 1865, 1910, 1930, 1950]))
                for t in stamps
            ]
            offsets = list(g.CASES["ten"])
            registrations = {0, 10, 50, 100}
            for cut in (0, 20):
                self.assertEqual(
                    fast(rows, wake, cut, offsets, registrations),
                    literal(rows, wake, cut, offsets, registrations),
                    i,
                )

    def test_future_witness_must_not_undo_a_miss(self):
        rows = [(-1440, 1000), (-1, 1010), (0, 1000), (1, 1010), (2, 1000)]
        metrics = fast(rows, 0, 0, [0, 1, 2], {1, 2})
        # There is no query at t=-1, and bookings at t=+1 belong only to the later device.
        self.assertEqual(metrics[:3], [3, 2, 2])
        self.assertEqual(metrics[10:17], [9, 6, 6, 2, 1, 0, 0])
        self.assertEqual(metrics, literal(rows, 0, 0, [0, 1, 2], {1, 2}))

    def test_neighbor_recovers_a_missed_spike(self):
        rows = [(-1440, 1000), (-179, 1001), (-178, 1000)]
        both = fast(rows, 0, 0, [0, 1], set())
        self.assertEqual(both[:3], [2, 2, 0])
        self.assertEqual(both[10:17], [6, 4, 4, 1, 0, 0, 0])

    def test_unavailable_at_registration_and_edge_of_future(self):
        for t in (-1440, -1331, -1330, -1329, -181, -180, -179, 60, 61, 169, 170, 171):
            rows = sorted([(-1470, 1500), (t, None), (t + 1, 1500)])
            offsets = g.CASES["ten"]
            self.assertEqual(
                fast(rows, 0, 0, offsets, set()), literal(rows, 0, 0, offsets, set())
            )

    def test_missing_rows_do_not_invent_a_price(self):
        for rows in ([], [(-100, 1000)], [(61, 1000)]):
            self.assertEqual(fast(rows, 0, 0, [0], {0}), literal(rows, 0, 0, [0], {0}))

    def test_stream_includes_last_minute_only_once(self):
        lo, hi = g.GRID[0] - g.DAY, g.GRID[-1] + g.LAST
        rows = g.cross.timeline(
            [
                (lo - 1, 999),
                (lo, 701),
                (lo + 5, 701),
                (lo + 5, 9999),
                (hi, 900),
                (hi + 1, 950),
            ],
            Counter(),
        )
        self.assertEqual(g.stream_cost(rows), 2)

    def test_collect_deduplicates_next_day_enrollments(self):
        seq = [(-1440, 1200), (-80, 1210), (-1, 1200)]
        with (
            patch.object(g.cross, "group", return_value=(3, {"Unleaded": {1: seq}})),
            patch.object(g, "GRID", range(0, 1600, 360)),
        ):
            hist, costs = g.collect()
            all_rows = g.aggregate(hist[0])
            self.assertEqual(all_rows["one"]["arms"]["high"]["origin"], 9)
            self.assertEqual(all_rows["one"]["arms"]["high"]["client"], 10)
            self.assertEqual(all_rows["one"]["arms"]["high"]["recovery"], 5)
            self.assertEqual(costs["updates"], 2)

    def test_dense_occupancy_replays_every_minute(self):
        rng = Random(314)
        for _ in range(15):
            events = sorted(rng.sample(range(-1900, 2100), 17))
            rows = [(-g.WARMUP - g.DAY + 3, 1990)] + [
                (t, rng.choice((1980, 1990, 1970, 1920, 1910, None))) for t in events
            ]
            times = [t for t, _ in rows]
            full = {}
            demand = set()
            until = 1923
            for t in range(until):
                seq = g.cross.enroll(rows, times, t)
                if isinstance(seq, str):
                    continue
                demand.update((t - g.DAY, t))
                full[t] = seq
            expected = Counter(origin=len(demand), watches=len(full), potential=until)
            for t, seq in full.items():
                timespan = range(t - g.SPAN, t + 1)
                expected["continuous"] += all(i in demand for i in timespan)
                hi = max(
                    rows[bisect_right(times, i) - 1][1] for i in timespan if i in demand
                )
                for cut in g.CUTS:
                    cap = seq[0][1] - cut
                    entry, _ = g.cross.target(seq, cap, t)
                    actual = entry is not None and entry > t - g.SPAN
                    expected["eligible_" + str(cut)] += actual
                    expected["miss_" + str(cut)] += actual and hi <= cap
            self.assertEqual(expected, g.dense_traffic(rows, 0, until))

    def test_report_tables(self):
        summary = g.read()
        report = (g.ROOT / "research/catch-share-grid.ko.md").read_text(
            encoding="utf-8"
        )
        labels = (
            "1대",
            "동시 12대",
            "1분 간격 12대",
            "6분 간격 12대",
            "10분 간격 12대",
            "1분 간격 60대",
        )
        expected = []
        for cut, step in (("0", "2"), ("20", "3")):
            for label, name in zip(labels, g.CASES, strict=True):
                b = summary["grids"][cut][name]
                arm = b["arms"][step]
                high = b["arms"]["high"]["origin"]
                expected.append(
                    f"| {label} | {b['watches']:,} | {b['eligible']:,} | {arm['miss']:,} / {arm['shared_miss']:,} | {arm['origin']:,} | {high:,} | {arm['origin'] / high:.2f} |"
                )
        for cut in ("0", "20"):
            for step in g.ARMS:
                arm = summary["grids"][cut]["crowd"]["arms"][step]
                label = "판매자 최고가" if step == "high" else step + "분"
                expected.append(
                    f"| {label} | {arm['client']:,} | {arm['recovery']:,} | {arm['origin']:,} | {arm['miss']:,} | {arm['shared_miss']:,} |"
                )
        self.assertEqual(
            expected,
            [
                s
                for s in report.splitlines()
                if s.startswith("| ") and not s.startswith(("| -", "| 기준", "| 간격"))
            ],
        )
        for n in summary["stream"]["dense"].values():
            self.assertIn(f"{n:,}", report)

    def test_pinned_results_and_tampering(self):
        report = g.read()
        for mutation in ("origin", "miss", "client", "shared_fp"):
            sample = deepcopy(report)
            sample["grids"]["0"]["same"]["arms"]["2"][mutation] += 1
            with self.assertRaises(ValueError):
                g.audit(sample)
        report["sources"]["plan"] = ""
        with self.assertRaises(ValueError):
            g.audit(report)
