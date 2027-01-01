"""No customer rows or external connections required."""

import hashlib
import json
import random
import unittest
from collections import Counter
from itertools import product

from optional import turns_interest as sim


def stepwise(mode, rows, first, order, used, attempts, limit, personal, today):
    """Recompute each next winner from scratch after updating the current rotation."""
    allocated = []
    served = Counter()
    left = set(rows)
    while left and len(allocated) < limit:

        def key(w):
            u = w[0]
            primary = first[w] if mode == "waiting" else 0
            tries = attempts[w] if mode in ("rotate", "fresh_cycle") else 0
            first_time = (
                first[w] != today if mode in ("fresh", "fresh_cycle") else False
            )
            prior = used[u] if mode in ("users", "rotate", "fresh_cycle") else 0
            turn = (
                served[u] if mode in ("users", "rotate", "fresh_cycle", "daily") else 0
            )
            return (first_time, primary, tries, prior + turn, order[w])

        chosen = min(left, key=key)
        allocated.append(chosen)
        left.remove(chosen)
        served[chosen[0]] += 1
        if personal:
            left = {w for w in left if w[0] != chosen[0]}
    return allocated


class RepeatedWatches(unittest.TestCase):
    def test_ledger(self):
        raw = sim.OUT.read_bytes()
        self.assertEqual(
            hashlib.sha256(raw).hexdigest(),
            "2992b93ad1264d4d25b56b0c4ce0c9d29ac5e2b19bf61c132a03c38ffc44ae4c",
        )
        data = json.loads(raw)
        sim.check(data)
        follow = json.loads(sim.FOLLOW.read_bytes())
        sim.check_follow(data, follow)
        self.assertEqual(sum(d["source"]["rows"] for d in data.values()), 16590557)
        self.assertEqual(sum(d["source"]["included"] for d in data.values()), 15587090)
        nov = data["2019-Nov"]["runs"]
        peak = nov["open"]["population"]
        self.assertEqual((peak["peak_people"], peak["peak_max_one"]), (1058, 39))
        main = nov["open"]["cases"]["500-all"]
        self.assertEqual(
            [main[k]["peak_people"] for k in sim.MODES], [361, 361, 500, 500, 500]
        )
        self.assertEqual([main[k]["absent"] for k in sim.MODES], [65, 77, 66, 71, 71])
        self.assertEqual(nov["fixed"]["cases"]["500-all"]["rotate"]["absent"], 56)
        self.assertEqual(
            [data[m]["runs"]["open"]["population"]["eligible"] for m in sim.MONTHS],
            [2290, 12, 25, 48],
        )
        main["daily"]["gained"] += 1
        with self.assertRaises(ValueError):
            sim.check(data)

    def test_pressure_and_first_run(self):
        raw = sim.FOLLOW.read_bytes()
        self.assertEqual(
            hashlib.sha256(raw).hexdigest(),
            "ef17ac693d804a6aec12e6c445a1cdfe8fe3454c6594eed2bb543c1a056d7d55",
        )
        follow = json.loads(raw)
        nov = follow["2019-Nov"]["main"]["open"]
        self.assertEqual(nov["first_ceiling"], 1088)
        self.assertEqual(nov["arms"]["fresh_cycle"]["continuous"], 1926)
        self.assertEqual(nov["arms"]["fifo"]["continuous"], 1922)
        self.assertEqual(
            [follow[m]["closer"]["open"]["peak"] for m in sim.MONTHS],
            [19882, 32, 106, 154],
        )
        nov["arms"]["fresh_cycle"]["continuous"] = 0
        with self.assertRaises(ValueError):
            sim.check_follow(json.loads(sim.OUT.read_bytes()), follow)

    def test_ranked_vs_recomputed(self):
        rand = random.Random(156)
        all_watches = list(product(range(4), range(4)))
        for _ in range(25):
            rows = rand.sample(all_watches, rand.randrange(1, len(all_watches) + 1))
            order = {w: i for i, w in enumerate(rows)}
            first = {w: rand.randrange(5) for w in rows}
            attempts = Counter({w: rand.randrange(5 - first[w]) for w in rows})
            users = Counter()
            for w in rows:
                users[w[0]] += attempts[w]
            limit = rand.randrange(15)
            for mode, cap in product(sim.EXTENDED, (False, True)):
                expected = stepwise(
                    mode, rows, first, order, users, attempts, limit, cap, 4
                )
                self.assertEqual(
                    sim.allocate(
                        mode, rows[::-1], order, first, users, attempts, limit, cap, 4
                    ),
                    expected,
                )

    def test_no_repeat_success_and_no_private_hint(self):
        a, b, c = (1, 1), (1, 2), (2, 1)
        observations = [[a, b, c], [a, b, c], [a, b, c]]
        order = {a: 0, b: 1, c: 2}
        calls = []

        def checkout(watch, day):
            calls.append((watch, day))
            return watch != a

        won, _, _, daily = sim.replay(observations, order, "rotate", 2, True, checkout)
        self.assertEqual(calls, [(a, 0), (c, 0), (b, 1), (a, 2)])
        self.assertEqual(won, {c: 0, b: 1})
        self.assertEqual(daily, [(2, 1, 1), (1, 1, 1), (1, 0, 0)])
        calls.clear()
        self.assertEqual(
            sim.replay(observations, order, "fifo", 0, False, checkout)[0], {}
        )
        self.assertEqual(calls, [])

    def test_all_ineligible_and_no_people(self):
        report = sim.measure({}, [[]] * 14, "open")
        for arms in report["cases"].values():
            for arm in arms.values():
                self.assertIsNone(arm["p95_lag"])
                self.assertEqual(arm["first"] + arm["absent"] + arm["late"], 0)

    def test_interrupted_window(self):
        valid = {0: [2, 3, 4], 1: [1, 3, 5], 2: [4]}
        self.assertEqual(sim.continuous(valid, {0: 4, 1: 3, 2: 4}), 2)
        self.assertEqual(sim.continuous(valid, {1: 1}), 1)

    def test_no_lookahead(self):
        a, b, c = (1, 1), (1, 2), (3, 1)
        order = {a: 0, b: 1, c: 2}
        for mode in sim.EXTENDED:
            first = []
            for suffix in ([[a], [b]], [[c]], [], [[a, b, c]] * 12):
                received = []

                def buy(w, d, received=received):
                    received.append((w, d))
                    return w != a

                sim.replay([[a, b, c], [a, c], *suffix], order, mode, 1, False, buy)
                first.append(tuple(pair for pair in received if pair[1] < 2))
            self.assertEqual(len(set(first)), 1)

    def test_first_time_rule_and_its_cost(self):
        a, b, c = (1, 1), (2, 2), (3, 1)
        order = {a: 0, b: 1, c: 2}
        days = [[a, b], [b, c], [c]]
        plain = sim.replay(days, order, "fifo", 1, False, lambda _w, _d: True)[0]
        urgent = sim.replay(days, order, "fresh_cycle", 1, False, lambda _w, _d: True)[
            0
        ]
        self.assertEqual(plain, {a: 0, b: 1, c: 2})
        self.assertEqual(urgent, {a: 0, c: 1})
