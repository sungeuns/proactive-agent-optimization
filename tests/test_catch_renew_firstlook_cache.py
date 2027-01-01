"""Cross-check interval merging against explicit active product snapshots."""

import copy
import random
import unittest
from unittest.mock import patch

from optional import catch_renew_firstlook_cache as c

T = c.d.WEEK


class Cache(unittest.TestCase):
    def test_grid_membership(self):
        for start in range(0, 130, 3):
            for stop in range(start, 700, 11):
                for p in (1, 3, 50, 300):
                    self.assertEqual(
                        c.ticks(start, stop, p),
                        sum(i % p == 0 for i in range(start, stop)),
                    )

    def test_merged_products(self):
        source = random.Random(951)
        events = []
        active = {}
        present = set()
        end = 3 * 86400
        prev = set()
        pending = 0
        spans = 0
        for t in range(-600, end, 60):
            changes = []
            for i in range(source.randrange(4)):
                item = source.randrange(7)
                who = source.randrange(9)
                price = 100 if source.randrange(4) == 0 else None
                changes.append((item, who, price))
            batch = {}
            for item, who, p in changes:
                if batch.setdefault((item, who), p) != p:
                    batch[item, who] = None
            for key, value in batch.items():
                if value:
                    active[key] = value
                else:
                    active.pop(key, None)
            if changes:
                events.append((T + t, {}, changes))
            if t >= 0:
                seen = {item for item, _ in active}
                pending += len(seen)
                spans += len(seen - prev)
                prev = seen
                present.update((item, t) for item in seen)
        work = c.Shared()
        c.d.replay(events, T + end, work)
        stats = work.summary()
        self.assertEqual(stats["all"], stats["noDrop"])
        self.assertEqual(stats["all"]["runs"], spans)
        self.assertEqual(stats["all"]["seconds"], pending * 60)
        for p in c.PERIODS:
            self.assertEqual(stats["all"][str(p)], sum(t % p == 0 for _, t in present))

    def test_one_ends_as_next_starts(self):
        work = c.Shared()
        events = [
            (T - 1, {}, [(3, 1, 100)]),
            (T + 300, {}, [(3, 1, None), (3, 2, 100)]),
        ]
        c.d.replay(events, T + 600, work)
        self.assertEqual(work.cost[3]["300"], 2)
        self.assertEqual(work.cost[3]["runs"], 1)

    def test_tick_at_price_change(self):
        work = c.Shared()
        events = [
            (T + 1, {1: 100}, [(1, 1, 100)]),
            (T + 300, {1: 95}, []),
            (T + 301, {1: 100}, []),
        ]
        with patch.object(c.d, "tally", work.count):
            c.d.replay(events, T + 305, work)
        self.assertEqual(work.hits["300ShortGain"], 1)
        self.assertEqual(work.hits["300Long"], 1)
        self.assertEqual(work.hits["3600Long"], 0)
        self.assertEqual(work.summary()["noDrop"]["products"], 0)

    def test_packed_request_counts(self):
        work = c.Shared()
        events = [
            (T, {}, [(item, 1, 100) for item in range(101)]),
            (T + 300, {}, [(item, 1, None) for item in range(97)]),
            (T + 601, {}, [(item, 1, None) for item in range(97, 101)]),
        ]
        c.d.replay(events, T + 900, work)
        stats = work.summary()
        self.assertEqual(stats["all"]["300"], 109)
        self.assertEqual(
            stats["batch"]["300"], {"ten": 13, "hundred": 4, "unlimited": 3}
        )
        self.assertEqual(
            stats["batch"]["3600"], {"ten": 11, "hundred": 2, "unlimited": 1}
        )

    def test_frozen(self):
        data = c.frozen()
        for group, key in (
            ("all", "seconds"),
            ("noDrop", "runs"),
            ("hits", "300Short"),
        ):
            faulty = copy.deepcopy(data)
            faulty[group][key] = 10**22
            with self.assertRaises(ValueError):
                c.verify(faulty)
