"""Direct ticks and dense arrays independently check sparse account arithmetic."""

import json
import random
import unittest
from collections import Counter
from copy import deepcopy

from optional import lantern_sparse_history as s


def body(rows):
    return len(json.dumps(rows, separators=(",", ":")).encode())


class Sparse(unittest.TestCase):
    def test_intervals(self):
        spans = [(1, 4), (1, 3), (4, 5), (9, 12), (6, 6)]
        self.assertEqual(list(s.groups(spans)), [(1, 5), (9, 12)])
        self.assertEqual(s.interval(300, 600, 600), (2, 2))
        self.assertEqual(s.interval(300, 601, 600), (2, 3))

    def test_explicit_prices(self):
        rng = random.Random(46383)
        for _ in range(1000):
            start = rng.randint(0, 1000)
            stop = rng.randint(start + 1, start + 7200)
            times = sorted(
                rng.sample(
                    range(start + 1, stop), min(stop - start - 1, rng.randrange(11))
                )
            )
            changes = [(t, rng.choice((100, 90, 80, 0)), False) for t in times]
            pages = {}
            for t, p, _ in changes:
                pages[(t + 299) // 300] = p
            expected = [stop] * 7
            for k in range(start // 300 + 1, (stop - 1) // 300 + 1):
                now = k * 300
                price = next((p for t, p, _ in reversed(changes) if t <= now), 100)
                if 0 < price <= 95:
                    for pos, enabled in enumerate(
                        (
                            True,
                            k in pages,
                            k in pages and 0 < pages[k] <= 95,
                            k in pages and k % 10 != 0,
                            k in pages or k % 10 == 0,
                            k - 1 in pages,
                            k % 10 != 0
                            and (k in pages or (k % 10 == 1 and k - 1 in pages)),
                        )
                    ):
                        if enabled:
                            expected[pos] = min(expected[pos], now)
            self.assertEqual(
                s.assess(changes, start, stop, 95, list(pages), pages), tuple(expected)
            )

    def test_lost_and_recovered(self):
        changes = [(2999, 90, False), (3300, 100, False)]
        pages = {10: 90, 11: 100}
        self.assertEqual(
            s.assess(changes, 0, 3600, 95, list(pages), pages),
            (3000, 3000, 3000, 3600, 3000, 3600, 3600),
        )
        self.assertEqual(s.assess(changes[:1], 0, 3600, 95, [10], pages)[-1], 3300)

    def test_bucket_end_unknown_and_item_without_watch(self):
        r = s.Replay()
        # No user except 1 may enroll (right cutoff).
        r.product(
            [
                (0, 0, 1, 100),
                (50, 0, 2, 90),
                (100, 0, 3, 100),
                (600, 0, 4, 90),
                (600, 0, 5, 95),
                (610, 0, 3, 90),
            ],
            s.f.DAY,
            {},
            "/123",
        )
        # Even unobserved-by-subscribers price changes belong to the public feed.
        r.product([(301, 0, 3, 100), (450, 0, 4, 110)], s.f.DAY, {}, "/456")
        result = r.finish(8)["counts"]
        self.assertEqual(
            [
                result[k]
                for k in (
                    "products",
                    "watches",
                    "changes",
                    "published",
                    "unknown",
                    "baseline",
                )
            ],
            [2, 1, 5, 4, 1, 0],
        )
        self.assertEqual(
            [result[k] for k in ("items", "batches", "selected_items")], [3, 3, 3]
        )
        self.assertEqual(r.feed[2], [(123, 0, 300), (456, 110, 150)])
        # The first offer opened at 50 and ended at 100, before any tick.
        # The price observed at 610 is a different opportunity.
        self.assertEqual(result["price_reads"], 1)

    def test_shared_breakpoints_including_registration(self):
        c, _ = s.combine(s.load())
        for factor, limit in ((10, 128), (100, 11)):
            low = s.shared_bytes(c, limit)
            high = s.shared_bytes(c, limit + 1)
            self.assertGreaterEqual(low["pool_sent"], factor * low["delta_body"])
            self.assertLess(high["pool_sent"], factor * high["delta_body"])
        for bad in (-1, True, 1.5):
            with self.assertRaises(ValueError):
                s.shared_bytes(c, bad)

    def test_one_user_two_watches_and_pre_enrollment_change(self):
        r = s.Replay()
        for number in (1, 2):
            # Exclude user 2 through a tied action.
            r.product(
                [(0, 0, 2, 100), (0, 1, 2, 0), (1, 0, 1, 110), (310, 0, 3, 100)],
                s.f.DAY + 1,
                {},
                f"/{number}",
            )
        row = r.finish(8)["counts"]
        self.assertEqual(
            [
                row[k]
                for k in (
                    "initial",
                    "batches",
                    "items",
                    "selected_batches",
                    "selected_items",
                    "stamp_batches",
                    "unnecessary",
                )
            ],
            [1, 2, 4, 2, 4, 1, 2],
        )

    def test_compare_materialized_snapshots(self):
        rng = random.Random(5932)
        for _ in range(150):
            n = 24
            actual = s.Snapshots()
            pool = s.Snapshots()
            dense = [[] for _ in range(n + 1)]
            shared = [[] for _ in range(n + 1)]
            for sku in range(17):
                slots = sorted(rng.sample(range(1, n + 1), rng.randint(1, 9)))
                prices = dict(zip(slots, range(98, 98 + len(slots)), strict=True))
                spans = []
                for tick in range(slots[0], n + 1):
                    pair = (sku, prices[max(t for t in slots if t <= tick)])
                    dense[tick].append(pair)
                    if rng.random() < 0.6:
                        shared[tick].append(pair)
                        spans.append((tick, tick + 1))
                actual.add(sku, prices, [(slots[0], n + 1)])
                pool.add(sku, prices, s.groups(spans))
            for ref, model, name in [
                (dense, actual, "catalog"),
                (shared, pool, "pool"),
            ]:
                c = Counter()
                model.finish(n, name, c)
                self.assertEqual(c[name + "_rows"], sum(map(len, ref[1:])))
                self.assertEqual(c[name + "_body"], sum(map(body, ref[1:])))
                self.assertEqual(
                    c[name + "_sent"],
                    sum(
                        body(ref[i])
                        for i in range(1, n + 1)
                        if i == 1 or ref[i] != ref[i - 1]
                    ),
                )
                if name == "catalog":
                    self.assertEqual(
                        c["delta_body"],
                        sum(
                            body(sorted(set(ref[i]) - set(ref[i - 1])))
                            for i in range(1, n + 1)
                        ),
                    )

    def test_raw_and_tampering(self):
        doc = s.load()
        c, h = s.combine(doc)
        self.assertEqual(
            (c["opportunities"], c["first"], c["late"]), (46183, 46074, 45860)
        )
        self.assertEqual(h["0"], 22746)
        for key in (
            "initial",
            "first",
            "restored",
            "empty",
            "items",
            "global_batches",
            "catalog_sent",
            "baseline",
        ):
            changed = deepcopy(doc)
            changed["parts"]["nov"]["counts"][key] = -1
            with self.assertRaises(ValueError):
                s.verify(changed)
