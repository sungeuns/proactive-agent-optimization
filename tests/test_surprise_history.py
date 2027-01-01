"""Reference implementation of the public price replay on miniature clocks."""

import json
import random
import unittest
from bisect import bisect_right

from optional import surprise_history as h


def reference(w, discount, method, loss, lag, offset):
    starts = set()
    count = missed = late = 0
    edges = []
    first = []
    for i, t in enumerate(w.times):
        if 100 * w.prices[i] <= (100 - discount) * w.prices[0]:
            if not edges or edges[-1][1] != t:
                edges.append([t, None])
            edges[-1][1] = w.times[i + 1] if i + 1 < len(w.times) else h.DAY
    if edges:
        first = edges[0]
    crossing = {a for a, _ in edges}
    for i, t in enumerate(w.times[1:], 1):
        if method == "target" and t not in crossing:
            continue
        count += 1
        if (loss == "tenth" and w.lost[i]) or (loss == "blackout" and t < 21600):
            missed += 1
            continue
        if t + lag >= h.DAY:
            late += 1
        elif method == "change" or any(a <= t < b for a, b in edges):
            starts.add(t + lag)
    if method == "backup":
        starts.update(range(offset, h.DAY, 21600))
    end = h.DAY
    for t in sorted(starts):
        if any(a <= t + 15 < b for a, b in edges):
            end = t + 15
            break
    success = int(end < h.DAY)
    same = int(bool(first) and end < first[1])
    quick = int(same and end < first[0] + 900)
    return [quick, same, success, sum(t < end for t in starts), count, missed, late]


class SurpriseHistory(unittest.TestCase):
    def test_source_precision(self):
        raw = b"use1-az1\tt3.nano\tLinux/UNIX\t0.002300\t2024-05-02T23:59:59+00:00\n"
        self.assertEqual(
            h.point(raw, "2024-05"), (("use1-az1", "t3.nano"), 172799, 2300)
        )
        for bad in (
            raw.replace(b"2300", b"230"),
            raw.replace(b"00:00", b"01:00"),
            raw.replace(b"-05-", b"-06-"),
        ):
            with self.assertRaises(ValueError):
                h.point(bad, "2024-05")

    def test_boundaries(self):
        w = h.Window((0, 10, 20, 30, 100, 200), (100, 90, 89, 91, 99, 90), (False,) * 6)
        self.assertEqual(h.intervals(w, 10), (90, [(10, 30), (200, h.DAY)]))
        self.assertEqual(h.fixed([(15, 16)], 300, 0), 15)
        self.assertEqual(h.fixed([(14, 15)], 300, 0), h.DAY)
        self.assertEqual(h.fixed([(h.DAY - 1, h.DAY)], 300, 285), h.DAY)
        self.assertEqual(h.polls(300, 285, h.DAY), 288)

    def test_exhaustive_small_schedules(self):
        rng = random.Random(19128)
        for _ in range(80):
            times = (0, *sorted(rng.sample(range(1, h.DAY), 20)))
            w = h.Window(
                times,
                (100,) + tuple(rng.randrange(82, 109) for _ in times[1:]),
                tuple(rng.choice((True, False)) for _ in times),
            )
            limit, spans = h.intervals(w, 5)
            for period in h.INTERVALS:
                offset = rng.randrange(period)
                expected = next(
                    (
                        i + 15
                        for i in range(offset, h.DAY - 15, period)
                        if w.prices[bisect_right(times, i + 15) - 1] <= 95
                    ),
                    h.DAY,
                )
                self.assertEqual(h.fixed(spans, period, offset), expected)
                self.assertEqual(
                    h.polls(period, offset, expected),
                    len(range(offset, expected, period)),
                )
            for loss in h.LOSSES:
                for lag in h.DELAYS:
                    offset = rng.randrange(21600)
                    observed = [[0] * 7 for _ in h.WAYS]
                    h.scores(w, limit, spans, loss, lag, offset, observed)
                    for key, r in zip(h.WAYS, observed, strict=True):
                        self.assertEqual(r, reference(w, 5, key, loss, lag, offset))

    def test_selective_wake_can_miss_new_lower_price(self):
        w = h.Window((0, 10, 60), (100, 99, 90), (False, False, True))
        t, spans = h.intervals(w, 5)
        observed = [[0] * 7 for _ in h.WAYS]
        h.scores(w, t, spans, "tenth", 60, 600, observed)
        self.assertEqual([row[1] for row in observed], [1, 0, 0, 1])

    def test_first_run_preserved(self):
        old = json.loads(
            h.REPORT.with_name("surprise-history-initial.json").read_bytes()
        )
        full = h.verify(json.loads(h.REPORT.read_bytes()))
        self.assertEqual(old["phases"], full["phases"])
        for key, v in old["findings"].items():
            self.assertEqual(v["summary"], full["findings"][key]["summary"])
            for k, result in v["policies"].items():
                self.assertEqual(result, full["findings"][key]["policies"][k])
        full["findings"]["2024-04_1"]["policies"]["price_tenth_600"][0] = 999999999
        with self.assertRaises(ValueError):
            h.verify(full)

    def test_held_month(self):
        from optional import surprise_history_phases as extra

        d = h.verify(json.loads(h.REPORT.read_bytes()))
        rows = json.loads(extra.REPORT.read_bytes())
        extra.verify(rows, d)
        self.assertEqual(sum(x["rows"] for x in d["source"].values()), 39604159)
        self.assertEqual(sum(x["selected"] for x in d["source"].values()), 2217329)
        t = d["findings"]["2024-06_5"]
        p = t["policies"]
        self.assertEqual(t["summary"]["eligible"], 1606)
        self.assertEqual(
            p["price_tenth_600"], [1449, 1500, 1500, 1500, 738256, 73987, 4]
        )
        self.assertEqual(
            p["change_tenth_600"], [1449, 1500, 1500, 663590, 738256, 73987, 4]
        )
        self.assertEqual(p["backup_tenth_600"][:4], [1456, 1561, 1561, 842322])
        self.assertEqual(p["target_tenth_600"][:4], [1449, 1449, 1449, 1449])
        self.assertEqual(
            [p["every_" + str(k)][1] for k in h.INTERVALS], [1156, 1474, 1605, 1606]
        )
        self.assertEqual(min(v[2] for v in rows["3600"]), 40525)
        self.assertEqual(max(v[2] for v in rows["3600"]), 42344)
