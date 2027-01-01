"""Small direct enumerations independent of the interval sweep."""

import copy
import random
import shutil
import unittest
from collections import Counter, defaultdict
from tempfile import TemporaryDirectory

from optional import catch_renew_firstfleet_history as fleet

source = fleet.source


def enumerate_single_page(events, watches, owners, duration):
    result = Counter(dict.fromkeys(source.METRICS, 0))
    cache, last = {}, {}
    for tick, updates in enumerate(events):
        now = tick * 300
        active = defaultdict(Counter)
        for item, owner, start, end, entry, short, long in watches:
            if not start <= now < end:
                continue
            if entry >= 0 and any(
                entry <= s < (short if duration == "short" else long)
                for s in range(0, now, 300)
            ):
                continue
            active[owner % owners][item] += 1
        result["ticks"] += 1
        result["peak"] = max(
            result["peak"], sum(row.total() for row in active.values())
        )
        for owner, row in active.items():
            for k in ("heads", "indexRows", "groups", "batches", "deltaPages"):
                result[k] += 1
            result["groupRows"] += 100
            result["watches"] += row.total()
            result["items"] += len(row)
            for threshold in (10, 100, 256):
                for n in row.values():
                    if n >= threshold:
                        result[f"items{threshold}"] += 1
                        result[f"watches{threshold}"] += n
            if last.get(owner) == tick - 1:
                result["deltaRows"] += len(updates)
                result["deltaWanted"] += sum(i in row for i in updates)
            else:
                result["deltaCold"] += 1
                result["deltaRows"] += 100
                result["deltaWanted"] += len(row)
            last[owner] = tick
            if owner not in cache:
                result["cold"] += 1
            else:
                dirty = {
                    p for batch in events[cache[owner] + 1 : tick + 1] for p in batch
                }
                if not dirty:
                    continue
                result["refreshed"] += 1
                result["unrelated"] += dirty.isdisjoint(row)
            result["sent"] += 100
            result["wanted"] += len(row)
            cache[owner] = tick
            if tick + 1 < len(events):
                result["checks"] += 1
                result["gone"] += bool(events[tick + 1])
    return dict(result)


class History(unittest.TestCase):
    def test_missed_tick_needs_two_versions(self):
        gap = fleet.gap
        records = [[0, 0] for _ in range(gap.SLOTS)]
        records[1] = [3, 1]
        records[2] = [2, 1]
        pages = [1] * gap.SLOTS
        kept, reset = [
            gap.outage(pages, {"short": records}, 1, depth, starts=[1])
            for depth in (2, 1)
        ]
        self.assertEqual(kept["requests"][0], gap.SLOTS)
        self.assertEqual(kept["shortNoHistory"][0], 2)
        self.assertEqual(reset["requests"][0], gap.SLOTS + gap.PAGES - 2)
        self.assertEqual(reset["short"][0], 2)
        self.assertEqual(reset["shortNoHistory"][0], 5)

    def test_frozen(self):
        data = fleet.frozen()
        for split in ("all", "other"):
            one = fleet.comparison(data[split]["long"]["1"])
            many = fleet.comparison(data[split]["long"]["100"])
            self.assertTrue(one["batchOverIndexed"] > 1 > many["batchOverIndexed"])
            self.assertGreater(one["batchOverDelta"], many["batchOverDelta"])
        for key in ("items", "deltaPages", "items256"):
            changed = copy.deepcopy(data)
            changed["all"]["long"]["1"][key] = -1
            with self.assertRaises(ValueError):
                fleet.verify(changed)

    def test_first_crossing_and_same_second_replacement(self):
        start = source.WEEK
        rows = list(
            source.project(
                [
                    (start - 30, {12345: 100}, [(12345, 432, 100)]),
                    (start, {12345: 95}, [(12345, 533, 100)]),
                    (start + 12, {12345: 95}, []),
                    (start + 100, {12345: 90}, []),
                    (start + 150, {}, [(12345, 432, None), (12345, 432, 100)]),
                ],
                start + 300,
            )
        )
        self.assertEqual(
            sorted(rows),
            [
                "P 0 0\n",
                "P 0 100\n",
                "R 0 32 0 150 0 13 100\n",
                "R 0 33 0 300 -1 -1 -1\n",
            ],
        )

    def test_stale_and_reentry(self):
        start = source.WEEK
        day = source.DAY
        events = [
            (start, {8: 100}, [(8, 101, 100)]),
            (start + day + 1, {8: 70}, []),
            (start + day + 3, {8: 105}, []),
            (start + day + 4, {8: 90}, []),
        ]
        rows = list(source.project(events, start + 3 * day))
        self.assertIn("P 0 86400\n", rows)
        self.assertIn("R 0 1 0 259200 86404 86405 172804\n", rows)

    @unittest.skipUnless(shutil.which("g++"), "g++ needed for replay")
    def test_direct_grid_and_rollover(self):
        rng = random.Random(365)
        events = [[99], [], [4], [2, 2], [], [99], [], [22, 99], [], [], []]
        final = len(events) * 300
        rows = [(0, i % 100, 0, 1200, -1, -1, -1) for i in range(260)]
        for _ in range(500):
            start = rng.randrange(final - 1)
            end = rng.randrange(start + 2, final + 1)
            entered = rng.randrange(start + 1, end)
            short = rng.randrange(entered + 1, end + 1)
            long = rng.randrange(short, end + 1)
            rows.append(
                (
                    rng.randrange(12),
                    rng.randrange(100),
                    start,
                    end,
                    entered,
                    short,
                    long,
                )
            )
        lines = [
            f"P {item} {300 * t}\n" for t, batch in enumerate(events) for item in batch
        ]
        lines.extend("R " + " ".join(map(str, row)) + "\n" for row in rows)
        with TemporaryDirectory() as directory:
            exe = source.compile_reducer(directory)
            data = source.run(exe, lines, len(events))
            # Two pages, of which the last has exactly one slot.
            full = source.run(exe, (f"R {i} 0 0 600 -1 -1 -1\n" for i in range(101)), 2)
        for duration in ("short", "long"):
            for owners in (1, 10, 100):
                self.assertEqual(
                    data["all"][duration][str(owners)],
                    enumerate_single_page(events, rows, owners, duration),
                )
        row = full["all"]["short"]["1"]
        self.assertEqual((row["groups"], row["groupRows"], row["sent"]), (4, 202, 101))
        self.assertEqual((row["deltaPages"], row["deltaRows"]), (3, 101))


if __name__ == "__main__":
    unittest.main()
