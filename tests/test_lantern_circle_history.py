"""Compare whole-watch counts and capacity limits with explicit timelines."""

import random
import unittest
from collections import Counter
from copy import deepcopy
from fractions import Fraction

from optional import lantern_circle_history as c


def manual(jobs, rate, ttl):
    # Enumerate every available completion slot. Never schedule using target data.
    pending = list(jobs)
    limit = jobs[-1].tick + ttl if jobs else 0
    accepted = []
    missed = []
    for k in range(1, limit * rate // c.STEP + 1):
        finish = Fraction(k * c.STEP, rate)
        while pending and pending[0].tick + ttl < finish:
            missed.append(pending.pop(0))
        if pending and pending[0].tick < finish:
            accepted.append((pending.pop(0), finish))
    missed.extend(pending)
    valid = [(t, finish) for j, finish in accepted for t in j.targets if finish < t.end]
    return Counter(
        served=len(accepted),
        overflow=len(missed),
        carried=sum(finish > j.tick + c.STEP for j, finish in accepted),
        dropped=sum(len(job.targets) for job in missed),
        stale=sum(len(job.targets) for job, _ in accepted) - len(valid),
        hits=len(valid),
        fast=sum(finish < t.begin + 60 for t, finish in valid),
        returned=sum(t.returned for t, _ in valid),
    )


class Circle(unittest.TestCase):
    def test_published_after_start_and_tied_actions(self):
        r = c.Replay()
        for n in (1, 2):
            r.product(
                [
                    (0, 0, 1, 100),
                    (10, 0, 2, 100),
                    (10, 1, 2, 0),
                    (150, 0, 3, 90),
                    (170, 0, 4, 90),
                    (300, 1, 4, 0),
                ],
                c.f.DAY + 500,
                {},
                f"/{n}",
            )
        # User 2 has tied action. User 4 exits exactly at observation.
        # User 3 entered at the last change and only the IDs arm considers it.
        self.assertEqual(r.c["watches"], 6)
        self.assertEqual(r.c["first"], 2)
        self.assertEqual([len(r.pools[k].jobs()) for k in c.ARMS], [2, 1, 1])
        self.assertEqual(r.pools["ids"].fan, [2, 2])
        self.assertEqual(r.pools["prices"].fan, [1, 1])
        self.assertEqual(len(r.pools["prices"].jobs()[0].targets), 2)

    def test_later_hit_and_unknown(self):
        r = c.Replay()
        r.product(
            [
                (0, 0, 1, 100),
                (1, 0, 2, 90),
                (25, 0, 3, 100),
                (300, 0, 4, 90),
                (300, 0, 5, 95),
                (600, 0, 6, 90),
            ],
            c.f.DAY,
            {},
            "",
        )
        self.assertEqual((r.c["opportunities"], r.c["first"]), (1, 0))
        self.assertEqual(r.pools["prices"].fan, [0, 1])
        self.assertEqual(r.pools["prices"].jobs()[0].targets, ())

    def test_single_watch_dense(self):
        rng = random.Random(3912323)
        for _ in range(500):
            times = sorted(rng.sample(range(1, 1501), rng.randint(0, 25)))
            data = [(0, 100)] + [(t, rng.choice((100, 95, 96, 90, 0))) for t in times]
            stop = rng.randint(1, 1800)
            rows = [(t, 0, i + 1, p) for i, (t, p) in enumerate(data)] + [
                (stop, 1, 1, 0)
            ]
            rng.shuffle(rows)
            r = c.Replay()
            r.product(rows, c.f.DAY, {}, "")
            prices = dict(data)
            changes = {t for i, (t, p) in enumerate(data) if i and data[i - 1][1] != p}
            p = 100
            first = False
            offered = False
            ended = False
            hit = False
            expected = {arm: [] for arm in c.ARMS}
            for t in range(1, stop):
                p = prices.get(t, p)
                good = 0 < p <= 95
                if good:
                    offered = True
                elif offered:
                    ended = True
                if t % 300 or hit or not any(t - 300 < t0 <= t for t0 in changes):
                    continue
                expected["ids"].append(t)
                expected["stamps"].append(t)
                if good:
                    expected["prices"].append(t)
                    hit = True
                    first = not ended
            self.assertEqual(r.c["opportunities"], int(offered))
            self.assertEqual(r.c["first"], int(first))
            for arm in c.ARMS:
                self.assertEqual([j.tick for j in r.pools[arm].jobs()], expected[arm])

    def test_explicit_queue(self):
        rng = random.Random(748114)
        for _ in range(250):
            jobs = []
            for u in range(rng.randrange(1, 50)):
                tick = rng.randint(1, 5) * 300
                targets = tuple(
                    c.Target(
                        tick - rng.randrange(120),
                        tick + rng.randrange(1, 1000),
                        bool(rng.randrange(2)),
                    )
                    for _ in range(rng.randrange(4))
                )
                jobs.append(c.Job(tick, u, tick - rng.randrange(1, 1000), targets))
            rng_policy = rng.choice(c.ORDERS)
            ordered = sorted(jobs, key=lambda x: c.order_key(x, rng_policy))
            rate = rng.randrange(1, 22)
            ttl = rng.choice(c.TTLS)
            self.assertEqual(c.simulate(ordered, rate, ttl), manual(ordered, rate, ttl))

    def test_exact_end_and_fast(self):
        t = c.Target
        jobs = [
            c.Job(
                300, 1, -1, (t(300, 310, True), t(250, 311, True), t(251, 311, False))
            )
        ]
        q = c.simulate(jobs, 30, 300)
        self.assertEqual(
            (q["hits"], q["fast"], q["returned"], q["stale"]), (2, 1, 1, 1)
        )
        q = c.simulate(jobs, 3000, 300)
        self.assertEqual(
            (q["hits"], q["fast"], q["returned"], q["stale"]), (3, 3, 2, 0)
        )

    def test_retain_or_release(self):
        jobs = [
            c.Job(t, j, 0, (c.Target(t, t + 900, True),))
            for t in (300, 1200, 1500)
            for j in range(4)
        ]
        self.assertEqual(c.burst(jobs, 1, 1)["served"], 3)
        # First slot gets one, then three new credits, then one. No borrowing.
        q = c.burst(jobs, 1, 6)
        self.assertEqual(
            (q["served"], q["spikes"], q["high"], q["overflow"]), (5, 1, 3, 7)
        )
        self.assertEqual(c.burst(jobs, 1, 2)["served"], 4)
        with self.assertRaises(ValueError):
            c.burst(reversed(jobs), 1, 2)

    def test_histograms_and_integrity(self):
        doc = c.load()
        data = c.combine(doc)
        self.assertEqual(data["counts"]["first"], 46074)
        self.assertEqual(data["prices"]["counts"]["accounts"], 43848)
        slots = data["prices"]["slots"]
        self.assertEqual(sum(v for k, v in slots.items() if int(k) > 19), 346)
        self.assertEqual(
            sum(int(k) * v for k, v in slots.items() if int(k) > 19), 39414
        )
        queue = data["prices"]["queue"]["10/1800/mixed"]
        credits = data["prices"]["rollover"]["10/6"]
        self.assertEqual((queue["served"], credits["served"]), (8396, 8396))
        self.assertEqual((queue["fast"], credits["fast"]), (108, 1548))
        self.assertEqual((queue["hits"], credits["hits"]), (8365, 8549))
        for months, expected in (
            (c.MONTHS, (28127, 46065)),
            (c.MONTHS[1:], (4034, 4294)),
        ):
            rows = c.combine(doc, months)["prices"]["rollover"]
            self.assertEqual((rows["100/1"]["hits"], rows["100/288"]["hits"]), expected)
        self.assertEqual(c.quantile(data["prices"]["slots"], 1000), 1661)
        self.assertEqual(c.quantile({"0": 99, "25": 1}, 990), 0)
        self.assertEqual(c.quantile({"0": 99, "25": 1}, 991), 25)
        for keys, value in [
            (["counts", "first"], True),
            (["counts", "slots"], 1),
            (["prices", "counts", "winners"], None),
            (["stamps", "slots", "01"], 0),
            (["ids", "products", "1"], 1),
            (["prices", "queue", "30/300/mixed", "hits"], 0),
            (["prices", "queue", "10/300/oldest", "carried"], 1),
            (["prices", "rollover", "10/1", "high"], 11),
            (["ids", "rollover", "100/6", "spikes"], 999999),
        ]:
            copy = deepcopy(doc)
            part = copy["parts"]["nov"]
            for key in keys[:-1]:
                part = part[key]
            part[keys[-1]] = value
            with self.assertRaises(ValueError):
                c.verify(copy)
