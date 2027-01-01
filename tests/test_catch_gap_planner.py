"""Cross-check the planners with visit subsets, explicit windows and no bit DP."""

import itertools as it
import json
import random
import unittest
from collections import Counter
from copy import deepcopy

from optional import catch_gap as lab
from optional import catch_gap_priority as timing
from tools import offerwatch_catch_gap as gap
from tools import offerwatch_catch_gap_priority as priority

BASE = 1800000000000


def holes(n, visit):
    """Lengths of unobserved runs, including empty runs at either endpoint."""
    widths = [0]
    for i in range(n):
        if i in visit:
            widths.append(0)
        else:
            widths[-1] += 1
    return widths


def direct_counts(n, visit):
    return sum(
        not set(visit).intersection(range(i, j + 1))
        for i in range(n)
        for j in range(i, n)
    )


def inputs(slots, rows, names, k, limit):
    return {
        "policy": {
            "consent": True,
            "until_ms": slots[-1] + 10000,
            "skus": names,
            "slots_ms": slots,
            "visits": k,
            "settle_ms": 1100,
            "grace_ms": 400,
            "reserve_ms": 4100,
        },
        "rows": rows,
        "allow_catalog": True,
        "cap": 100000,
        "max_gap": limit,
    }


def intervals(data):
    policy = data["policy"]
    result = []
    for row in data["rows"]:
        if row["sku"] not in policy["skus"]:
            continue
        eligible = set()
        for j, start in enumerate(policy["slots_ms"]):
            if start - row["start_ms"] < policy["settle_ms"]:
                continue
            stop = start + policy["grace_ms"] + policy["reserve_ms"]
            if stop < row["end_ms"] and stop < policy["until_ms"]:
                eligible.add(j)
        if eligible:
            result.append(eligible)
    return result


def oracle(data):
    policy = data["policy"]
    slots = policy["slots_ms"]
    n = len(slots)
    observed = intervals(data)
    pairs = list(it.combinations(range(n), policy["visits"]))
    runs = {p: holes(n, p) for p in pairs}
    best_gap = min(max(g) for g in runs.values())
    possible = [p for p in pairs if max(runs[p]) <= data["max_gap"]]
    if not possible:
        return {"status": "impossible", "minimum_gap": best_gap}
    hits = {p: sum(bool(x.intersection(p)) for x in observed) for p in possible}
    first = {p: sum(min(x) in p for x in observed) for p in possible}
    order = data.get("priority", "spread")

    def rank(p):
        return (
            -hits[p],
            -first[p] if order == "opening" else 0,
            max(runs[p]),
            sum(v**2 for v in runs[p]),
            p,
        )

    sel = min(possible, key=rank)
    return {
        "status": "planned",
        "times_ms": [slots[i] for i in sel],
        "announced_hits": hits[sel],
        "opening_hits": first[sel],
        "minimum_gap": best_gap,
        "planned_gap": max(runs[sel]),
        "priority": order,
        "missed_intervals": direct_counts(n, sel),
        "all_intervals": sum(range(n + 1)),
    }


class Planner(unittest.TestCase):
    def test_irregular_clock_unknown_products_and_subsets(self):
        rng = random.Random(24103)
        impossible = 0
        different = 0
        for _ in range(600):
            n = rng.randint(1, 10)
            k = rng.randint(1, n)
            slots = list(
                it.accumulate(
                    (rng.randrange(5000, 30000) for _ in range(n)), initial=BASE
                )
            )[1:]
            products = [f"SKU-{i:03}" for i in range(rng.randrange(1, 20))]
            selected = sorted(rng.sample(products, rng.randint(1, len(products))))
            rows = []
            for sku in products:
                if rng.randrange(4) == 0:
                    continue
                x, y = sorted(rng.choices(slots, k=2))
                rows.append(
                    {
                        "sku": sku,
                        "start_ms": x - 1100 + rng.randint(-2, 2),
                        "end_ms": y + 4500 + rng.randint(-2, 2),
                    }
                )
            data = inputs(slots, rows, selected, k, rng.randint(0, n))
            before = deepcopy(data)
            a = priority.prepare(data)
            b = priority.prepare(data | {"priority": "opening"})
            self.assertEqual(a, oracle(data))
            self.assertEqual(b, oracle(data | {"priority": "opening"}))
            self.assertEqual(data, before)
            if a["status"] == "impossible":
                impossible += 1
            else:
                self.assertEqual(a["announced_hits"], b["announced_hits"])
                self.assertGreaterEqual(b["opening_hits"], a["opening_hits"])
                different += a["times_ms"] != b["times_ms"]
        self.assertGreater(impossible, 40)
        self.assertGreater(different, 10)

    def test_exact_floor_every_size_up_to_twelve(self):
        for n in range(1, 13):
            for k in range(1, n + 1):
                visits = list(it.combinations(range(n), k))
                best = min(max(holes(n, v)) for v in visits)
                self.assertEqual(gap.minimum(n, k), best)
                choice = gap.choose([0] * n, k, best)
                self.assertEqual(len(choice), k)
                self.assertEqual(max(holes(n, choice)), best)
                if best:
                    with self.assertRaises(ValueError):
                        gap.choose([0] * n, k, best - 1)

    def test_unknowns_at_boundary(self):
        for n in range(1, 10):
            for k in range(n + 1):
                for p in it.combinations(range(n), k):
                    widths = holes(n, p)
                    self.assertEqual(gap.gaps(n, p), tuple(widths))
                    self.assertEqual(
                        direct_counts(n, p), sum(x * (x + 1) // 2 for x in widths)
                    )
                    self.assertEqual(
                        gap.objective([0] * n, p),
                        (0, max(widths), sum(x * x for x in widths), p),
                    )

    def test_primary_coverage_beats_earlier_checks_with_sparse_high_bits(self):
        # A large number of earlier opening slots must never outweigh one new SKU.
        names = [f"S{i:03}" for i in range(100)]
        slots = [BASE + i * 10000 for i in range(4)]
        rows = [
            {
                "sku": name,
                "start_ms": slots[0 if i < 99 else 2] - 2000,
                "end_ms": slots[2] + 5000,
            }
            for i, name in enumerate(names)
        ]
        data = inputs(slots, rows, names, 1, 4) | {"priority": "opening"}
        result = priority.prepare(data)
        self.assertEqual(result, oracle(data))
        self.assertEqual(
            (result["times_ms"], result["announced_hits"], result["opening_hits"]),
            ([slots[2]], 100, 1),
        )
        data["rows"] = rows[-1:]
        self.assertEqual(priority.prepare(data), oracle(data))

    def test_zero_announcements_every_slot_needed(self):
        slots = [BASE + i * 5000 for i in range(16)]
        data = inputs(slots, [], ["S"], 16, 0) | {"priority": "opening"}
        self.assertEqual(priority.prepare(data), oracle(data))
        self.assertEqual(priority.prepare(data)["missed_intervals"], 0)

    def test_explicit_permissions_and_restricted_modes(self):
        data = inputs([BASE], [], ["S"], 1, 0)
        data["allow_catalog"] = False
        data["policy"]["consent"] = False
        self.assertEqual(priority.prepare(data, preview=True), oracle(data))
        with self.assertRaises(ValueError):
            priority.prepare(data)
        data["policy"]["consent"] = True
        with self.assertRaises(ValueError):
            priority.prepare(data)
        data["allow_catalog"] = True
        for bad in (
            {"priority": "unknown"},
            {"priority": None},
            {"max_gap": True},
            {"cap": False},
            {"other": "field"},
            {"allow_catalog": 1},
        ):
            with self.assertRaises(ValueError):
                priority.prepare(data | bad)
        for names in (["A", "a"], [f"M{i:03}" for i in range(101)]):
            data["policy"]["skus"] = names
            with self.assertRaises(ValueError):
                priority.prepare(data)


class CompleteControls(unittest.TestCase):
    def test_every_three_announcements_and_every_hidden_interval(self):
        saved = json.loads(lab.FILE.read_bytes())
        pairs = list(it.combinations(range(8), 2))
        trips = [(i,) for i in range(8)] + pairs
        ranges = [frozenset(range(a, b + 1)) for a in range(8) for b in range(a, 8)]
        hit = {v: [int(bool(p.intersection(v))) for p in ranges] for v in trips}
        at_start = {v: [int(min(p) in v) for p in ranges] for v in pairs}
        surprise = {v: sum(hit[v]) for v in trips}
        by_length = {
            v: Counter(str(len(p)) for p in ranges if p.intersection(v)) for v in trips
        }
        worst = {v: max(holes(8, v)) for v in trips}
        squares = {v: sum(x * x for x in holes(8, v)) for v in trips}
        tie = {v: (worst[v], squares[v], v) for v in trips}
        self.assertEqual([v for v in pairs if worst[v] <= 2], [(2, 5)])
        self.assertEqual(max(surprise.values()), 27)
        methods = [
            "prior",
            "fill",
            "tight",
            "bounded",
            "ties",
            "squares",
            *(f"regular{i}" for i in range(4)),
        ]
        table = {m: Counter() for m in methods}
        lengths = {m: Counter() for m in methods}
        first_table = {
            m: Counter() for m in ("keep", "spread", "opening", "cap3", "first3")
        }
        count = 0
        for indices in it.combinations_with_replacement(range(36), 3):
            count += 1
            a, b, c = indices
            scores = {v: hit[v][a] + hit[v][b] + hit[v][c] for v in trips}
            ceiling = max(scores.values())
            prior = next(v for v in trips if scores[v] == ceiling)
            fill = min((v for v in pairs if set(prior).issubset(v)), key=tie.get)
            rank = {v: (-scores[v], *tie[v]) for v in pairs}
            expected = {
                "prior": prior,
                "fill": fill,
                "tight": (2, 5),
                "bounded": min((v for v in pairs if worst[v] <= 3), key=rank.get),
                "ties": min(pairs, key=rank.get),
                "squares": min(pairs, key=lambda v, s=scores: (-s[v], squares[v], v)),
                **{f"regular{i}": (i, i + 4) for i in range(4)},
            }
            # Derive the ceiling by directly counting all 36 possible hidden windows.
            self.assertEqual(ceiling, scores[fill])
            upper = max(scores[v] * 36 + surprise[v] for v in pairs)
            best = expected["squares"]
            self.assertEqual(upper, scores[best] * 36 + surprise[best])
            self.assertGreaterEqual(surprise[best], surprise[expected["ties"]])
            self.assertGreaterEqual(surprise[fill], surprise[prior])
            masks = [
                sum(1 << j for j, x in enumerate(indices) if slot in ranges[x])
                for slot in range(8)
            ]
            self.assertEqual(gap.choose(masks, 2, 3), expected["bounded"])
            self.assertEqual(gap.choose(masks, 2, 8), expected["ties"])
            initial = {
                v: at_start[v][a] + at_start[v][b] + at_start[v][c] for v in pairs
            }
            order = {v: (-scores[v], -initial[v], *tie[v]) for v in pairs}
            choices = {
                "keep": fill,
                "spread": expected["ties"],
                "cap3": expected["bounded"],
                "opening": min(pairs, key=order.get),
                "first3": min((v for v in pairs if worst[v] <= 3), key=order.get),
            }
            self.assertEqual(priority.by_first(masks, 2, 3), choices["first3"])
            self.assertEqual(priority.by_first(masks, 2, 8), choices["opening"])
            for label, v in choices.items():
                first_table[label].update(
                    cases=1,
                    visits=2,
                    known=scores[v],
                    initial=initial[v],
                    unknown=surprise[v],
                    unknown_initial=sum(at_start[v]),
                )
            for name, choice in expected.items():
                known = scores[choice]
                hidden = surprise[choice]
                table[name].update(
                    known=known,
                    visits=len(choice),
                    surprise=hidden,
                    skipped=ceiling - known,
                    total=36 * known + hidden,
                    reassigned=int(choice != fill),
                    improved=int(hidden > surprise[fill]),
                    degraded=int(hidden < surprise[fill]),
                )
                lengths[name].update(by_length[choice])
        self.assertEqual((count, count * 36), (8436, 303696))
        self.assertEqual({k: dict(v) for k, v in table.items()}, saved["table"])
        self.assertEqual({k: dict(v) for k, v in lengths.items()}, saved["lengths"])
        self.assertEqual(table["tight"]["surprise"], 27 * count)
        self.assertEqual(table["squares"]["total"], table["ties"]["total"])
        self.assertEqual(
            {k: dict(v) for k, v in first_table.items()},
            json.loads(timing.FILE.read_bytes())["table"],
        )
