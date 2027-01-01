import random
import unittest
from copy import deepcopy

from optional import catch_renew_firstreturn_tail as t

q = t.queue


class TestTail(unittest.TestCase):
    def test_utc_endpoint_ends_earlier_label(self):
        e = [
            (0, "+", 1, 0, 0),
            (1, "P", 1, 70, 0),
            (1, "D", 1, 70, 1),
            (1, "W", 1, 9, 9),
            (10, "P", 1, 60, 0),
            (10, "D", 1, 60, 1),
            (10, "W", 1, 4, 10),
            (20, "-", 1, 0, 0),
        ]
        group = t.replay(e, (10,), 20)["10"]
        self.assertEqual(group["stat"]["windows"], 2)
        self.assertEqual(group["stat"]["lowered"], 1)
        self.assertEqual(group["stat"]["long"], 0)
        self.assertEqual(group["cases"]["held/20/all/5"]["items"], 1)
        self.assertEqual(group["cases"]["held/20/all/5"]["checks"], 0)

    def test_not_yet_published_and_frozen_universe(self):
        e = [
            (1, "+", 1, 0, 0),
            (1, "P", 1, 99, 0),
            (1, "D", 1, 99, 1),
            (1, "W", 1, 29, 30),
            (20, "+", 2, 0, 0),
            (20, "P", 2, 20, 0),
            (20, "D", 2, 20, 1),
            (21, "P", 2, 21, 0),
            (40, "-", 2, 0, 0),
            (40, "-", 1, 0, 0),
        ]
        row = t.replay(e, (20,), 40)["20"]
        self.assertEqual(row["stat"]["active"], 2)
        self.assertEqual(row["peak"]["stat"]["drops"], 1)
        self.assertEqual(row["stat"]["priorShort"], 0)
        self.assertEqual(row["cases"]["old/20/all/5"]["short"], 0)
        self.assertEqual(row["cases"]["old/20/all/5"]["long"], 1)
        self.assertEqual(row["cases"]["ascending/5"]["short"], 1)

    def test_latest_price_same_after_interruption(self):
        drops = [(0, 1, 50), (1, 2, 30), (3, 1, 45)]
        prices = {1: (3, 45), 2: (4, 30)}
        self.assertEqual(t.project(drops, prices, "old"), [1, 2, 1])
        self.assertEqual(t.project(drops, prices, "new"), [1, 2, 1])
        self.assertEqual(t.project(drops, prices, "latest"), [1, 2])
        self.assertEqual(t.project(drops, prices, "held"), [1])
        self.assertEqual(t.condition(1, 30, prices[2]), "returned")
        self.assertEqual(t.condition(1, 30, (3, 0)), "unknown")

    def test_interest_bit_ranks_match_sorts(self):
        state = t.State()
        r = random.Random(354)
        universe = list(range(1, 3001))
        for i, item in enumerate(r.sample(universe, 2400)):
            state.observe(i, "+", item, 0)
        for i, item in enumerate(r.sample(list(state.starts), 300)):
            state.observe(i + 3000, "-", item, 0)
        for ix, item in enumerate(sorted(state.starts)):
            self.assertEqual(
                state.pages(item),
                {
                    "ascending": ix // 100 + 1,
                    "descending": (2099 - ix) // 100 + 1,
                    "eight": ix // 800 + 1,
                    "personal": 1,
                },
            )

    def test_cost_does_not_depend_on_labels(self):
        s = t.State()
        s.observe(1, "+", 1, 0)
        s.observe(1, "P", 1, 80)
        d = [(1, 1, 80)]
        labels = {(1, 1): [(40, 41), (90, 95)]}
        a = t.measure(0, 10, d, labels, s)[1]
        b = t.measure(0, 10, d, {}, s)[1]
        for k in a:
            for name in ("checks", "pages", "items"):
                self.assertEqual(a[k][name], b[k][name])
        self.assertEqual(a["old/20/all/5"]["short"], 2)
        self.assertEqual(b["old/20/all/5"]["short"], 0)

    def test_public_record_round_trip_dense_and_sparse(self):
        for n in (0, 1, 4096, 4097, 65535):
            ids = list(range(1, n + 1))
            encoded = q.encode(ids + ids[:1])
            self.assertEqual(q.decode(encoded), ids)
            self.assertEqual(len(encoded), 1 + min(n * 2, 8192))
        for invalid in (
            b"",
            b"L\x00",
            b"L\x00\x00",
            b"M" + bytes(8192),
            b"L\x00\x02\x00\x01",
        ):
            with self.assertRaises(ValueError):
                q.decode(invalid)

    def test_service_slots_by_independent_scan(self):
        r = random.Random(353)
        for _ in range(240):
            active = set(r.sample(range(1, 201), 120))
            pages = list(q.packets(r.choices(range(1, 201), k=r.randrange(300)), "old"))
            rate, lanes, width = (
                r.choice(q.RATES),
                r.choice(q.LANES),
                r.choice(q.WIDTHS),
            )
            due, cost = q.verification(pages, active, rate, lanes, width)
            seen = {}
            ready = [0] * lanes
            at = 0
            requests = 0
            for ids, length in pages:
                at += 5 * rate + length
                new = []
                for i in ids:
                    if i in active and i not in new and i not in seen:
                        new.append(i)
                while new:
                    part = new[:width]
                    del new[:width]
                    k = ready.index(min(ready))
                    ready[k] = max(ready[k], at) + 5 * rate + 32 + 6 * len(part)
                    for item in part:
                        seen[item] = ready[k]
                    requests += 1
            self.assertEqual(due, seen)
            self.assertEqual(
                cost,
                [
                    len(pages),
                    requests,
                    sum(p[1] for p in pages),
                    32 * requests + 6 * len(seen),
                ],
            )

    def test_price_episode_resets_and_boundaries(self):
        h = [(0, 100), (2, 106), (4, 100)]
        self.assertIn("exact105", t.prices.classify(h, 4, 4, 100))
        self.assertNotIn("returned", t.prices.classify(h, 4, 2, 100))
        self.assertNotIn(
            "above105", t.prices.classify([(0, 100), (2, 105), (4, 100)], 4, 4, 100)
        )
        self.assertIn(
            "unknown", t.prices.classify([(0, 100), (1, 0), *h[1:]], 4, 4, 100)
        )
        self.assertIn("outside", t.prices.classify(h, 4, 5, 100))

    def test_aggregation_and_mutations(self):
        data = t.frozen()
        for key in ("gainLong", "lossShort", "checks"):
            changed = deepcopy(data)
            changed["gaps"]["28800"]["cases"]["old/100/all/5"][key] += 1
            with self.assertRaises(ValueError):
                t.verify(changed)
        changed = deepcopy(data)
        changed["gaps"]["28800"]["queue"]["102400/1/direct"][3] += 1
        with self.assertRaises(ValueError):
            t.verify(changed)

    def test_peak_interval_and_total_consistency(self):
        g = t.frozen()["gaps"]["28800"]
        self.assertEqual(g["peak"]["stat"]["windows"], 52020)
        self.assertEqual(g["stat"]["windows"], 104517)
        self.assertEqual(
            g["queue"]["102400/1/100/body"], [435, 320, 53724, 116248, 89181, 96108]
        )
        self.assertEqual(g["cases"]["old/100/all/5"]["short"], 89177)
