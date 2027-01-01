"""Validate public price events against an independent chronological replay."""

import json
import random
import unittest

from optional import surprise_bands as b
from optional.surprise_history import Window


def reference(w, flags, ids, limit, retry):
    first = next(i for i, p in enumerate(w.prices) if p <= limit)
    end = next(
        (
            t
            for t, p in zip(w.times[first:], w.prices[first:], strict=True)
            if p > limit
        ),
        86400,
    )
    status = [0] * 4
    if first not in ids:
        status[0] = 1
    elif flags[first][0]:
        status[1] = 1
    elif w.times[first] + 615 >= end:
        status[2] = 1
    else:
        status[3] = 1
    deliveries = []
    for i in ids:
        for attempt in range(2 if retry else 1):
            if not flags[i][attempt]:
                deliveries.append((w.times[i] + 120 * attempt + 600, i))
    seen = set()
    reads = set()
    finish = 86400
    for t, i in sorted(deliveries):
        if i in seen or t >= finish:
            continue
        seen.add(i)
        if w.prices[i] > limit:
            continue
        reads.add(t)
        j = max(index for index, tick in enumerate(w.times) if tick <= t + 15)
        if w.prices[j] <= limit:
            finish = min(finish, t + 15)
    return [
        *status,
        int(finish < end),
        int(finish < end and finish < w.times[first] + 900),
        int(finish < 86400),
        len(reads),
    ]


class PublicBands(unittest.TestCase):
    def test_shared_levels(self):
        values = (10000, 9940, 9800, 9750, 9760, 9750, 9540, 8800, 9600, 9400, 9200)
        p = b.signals(values)
        self.assertEqual(p["steps"], [2, 6, 7, 9])
        self.assertEqual(p["inside"], list(range(2, 11)))
        self.assertEqual(p["deeper"], [2, 3, 5, 6, 7, 9, 10])
        self.assertEqual(p["low"], [2, 3, 6, 7])
        self.assertEqual(p["deep"], [7, 9, 10])
        self.assertEqual(
            b.private(values, 9750), {"cross": [3, 5], "under": [3, 5, 6, 7, 8, 9, 10]}
        )
        self.assertEqual(b.cap(12345, 150), 12159)
        self.assertEqual(b.signals((10, 9))["steps"], [1])

    def test_sorted_reference(self):
        rng = random.Random(987221)
        for _ in range(80):
            times = (0, *sorted(rng.sample(range(1, 86400), 25)))
            prices = (10000, *[rng.randrange(8900, 10300) for _ in times[1:]])
            flags = [(bool(rng.randrange(2)), bool(rng.randrange(2))) for t in times]
            w = Window(times, prices, ())
            limit = rng.randrange(9450, 9900)
            start = next((i for i, p in enumerate(prices) if p <= limit), None)
            if start is None:
                continue
            stop = next(
                (times[i] for i in range(start, len(times)) if prices[i] > limit), 86400
            )
            for ids in (b.signals(prices) | b.private(prices, limit)).values():
                for retry in (True, False):
                    row = [0] * 10
                    b.score(w, flags, ids, start, stop, limit, row, retry)
                    self.assertEqual(row[2:], reference(w, flags, ids, limit, retry))

    def test_lost_then_earlier_delivery_and_duplicate(self):
        w = Window((0, 100, 150, 220), (1000, 900, 890, 880), ())
        for flags, expected in (
            ([(False, False), (True, False), (False, False), (False, False)], 1),
            ([(False, False), (True, False), (True, True), (False, False)], 1),
            ([(False, False), (True, True), (True, True), (True, True)], 0),
        ):
            row = [0] * 10
            b.score(w, flags, [1, 2, 3], 1, 86400, 950, row, True)
            self.assertEqual(row[2:5], [0, 1, 0])
            self.assertEqual(row[6:], [expected] * 4)

    def test_end_is_exclusive_and_blackout_is_correlated(self):
        w = Window((0, 21600 - 120, 86400 - 615), (100, 99, 95), ())
        flags = b.mask(w, [], "blackout")
        self.assertEqual(flags[1], (True, False))
        row = [0] * 10
        b.score(w, flags, [1, 2], 2, 86400, 95, row, False)
        self.assertEqual(row[2:], [0, 0, 1, 0, 0, 0, 0, 1])

    def test_common_vs_private(self):
        rows = b.verify(json.loads(b.REPORT.read_bytes()))
        for m in b.SOURCES:
            for k, v in rows[m]["targets_bps"].items():
                a = v["policies"]["tenth"]
                if int(k) >= 100:
                    self.assertEqual(a["inside"][6:], a["all"][6:])
                    self.assertEqual(a["inside_repeat"][6:], a["under_repeat"][6:])
                    self.assertEqual(a["low"][2], 0)
                if int(k) in b.PUBLIC:
                    self.assertEqual(a["steps"][2], 0)
        rows["2024-07"]["targets_bps"]["500"]["policies"]["tenth"]["steps"][2] += 1
        with self.assertRaises(ValueError):
            b.verify(rows)

    def test_registration_time(self):
        self.assertTrue(b.covered(10000, 500, 9500))
        self.assertTrue(b.covered(10000, 500, 9250))
        self.assertFalse(b.covered(10000, 500, 9501))
        self.assertFalse(b.covered(10000, 500, b.cap(11000, 500)))
        with self.assertRaises(ValueError):
            b.covered(True, 500, 1)
        # If every possible accepted price is in a public range, the two
        # independently filtered revision lists must be identical.
        for price in range(101, 143):
            for minimum in (100, 500):
                floor = b.cap(price, minimum)
                for ceiling in range(75, price):
                    self.assertEqual(
                        b.covered(price, minimum, ceiling),
                        all(p <= floor for p in range(1, ceiling + 1)),
                    )

    def test_independent_month(self):
        m = json.loads(b.REPORT.read_bytes())["2024-07"]
        self.assertEqual(m["source"]["rows"], 13382943)
        p = m["targets_bps"]["500"]["policies"]["tenth"]
        self.assertEqual(p["all"], [770939, 0, 0, 884, 0, 7663, 7945, 7663, 7945, 7945])
        self.assertEqual(
            p["deep_repeat"], [12257, 12257, 0, 884, 0, 7663, 8486, 8458, 8486, 8487]
        )
        q = m["targets_bps"]["750"]["policies"]["tenth"]
        self.assertEqual((q["steps"][2], q["steps"][6], q["deep"][6]), (861, 17, 800))
