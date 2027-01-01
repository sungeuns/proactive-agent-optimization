"""Independent search over visit pairs, including all 960 saved holdout baskets."""

import json
import random
import unittest
from collections import Counter
from itertools import combinations, combinations_with_replacement, product

from optional import catch_window_jitter as study
from tools import offerwatch_catch_window_jitter as engine

BASE = 1800000000000
STEP = 60000


def merchant(intervals):
    return [
        {
            "sku": f"P{i}",
            "start_ms": BASE + a * STEP - 1000,
            "end_ms": BASE + z * STEP + 5501,
        }
        for i, (a, z) in enumerate(intervals)
    ]


def consent(rows, slots=4, visits=2):
    return {
        "consent": True,
        "until_ms": BASE + slots * STEP,
        "skus": [r["sku"] for r in rows],
        "slots_ms": [BASE + j * STEP for j in range(slots)],
        "visits": visits,
        "settle_ms": 1000,
        "grace_ms": 500,
        "reserve_ms": 5000,
    }


def cartesian_oracle(rows, p, offsets):
    """Enumerate independent shifts for every SKU, including mixed early/late cases."""
    approved = [x for x in rows if x["sku"] in p["skus"]]
    worlds = list(product(offsets, repeat=len(approved)))

    def hit(r, d, t):
        return t - d - r["start_ms"] >= p["settle_ms"] and t + p["reserve_ms"] + p[
            "grace_ms"
        ] < min(r["end_ms"] + d, p["until_ms"])

    best = 0
    selected = ()
    for count in range(1, p["visits"] + 1):
        for slots in combinations(p["slots_ms"], count):
            score = sum(
                any(hit(r, d, t) for t in slots)
                for world in worlds
                for r, d in zip(approved, world, strict=True)
            )
            if score > best:
                best = score
                selected = slots
    # Each (item, shift) pair is repeated once per assignment to the other items.
    matches, remainder = divmod(best, len(offsets) ** max(0, len(approved) - 1))
    if remainder:
        raise AssertionError("Inconsistent projection of independent shifts")
    return {
        "times_ms": list(selected),
        "offsets_ms": offsets,
        "matched_scenarios": matches,
        "total_scenarios": len(approved) * len(offsets),
    }


class OffsetPlanner(unittest.TestCase):
    def test_exhaustive_pairs_of_sale_intervals(self):
        ranges = list(combinations_with_replacement(range(4), 2))
        families = ([0], [0, STEP], [-STEP, 0], [-STEP, 0, STEP])
        count = 0
        for bounds in combinations_with_replacement(ranges, 2):
            rows = merchant(bounds)
            for visits, offsets in product((1, 2, 3), families):
                p = consent(rows, visits=visits)
                self.assertEqual(
                    engine.forecast(rows, p, offsets),
                    cartesian_oracle(rows, p, offsets),
                    (bounds, p, offsets),
                )
                count += 1
        self.assertEqual(count, 660)

    def test_ordered_irregular_millisecond_shifts_and_unwatched_items(self):
        rng = random.Random(24004)
        for case in range(60):
            rows = merchant([(0, 1), (1, 3), (2, 2), (0, 3)])
            p = consent(rows)
            p["skus"] = p["skus"][:3]
            p["slots_ms"] = [s + rng.randint(-450, 450) for s in p["slots_ms"]]
            p["until_ms"] = p["slots_ms"][-1] + rng.randint(1, 8500)
            shifts = [rng.randint(-500, -1), 0, rng.randint(1, 500)]
            with self.subTest(case=case):
                self.assertEqual(
                    engine.forecast(rows, p, shifts), cartesian_oracle(rows, p, shifts)
                )

    def test_visit_can_cover_several_shifts_without_recounting(self):
        one = merchant([(0, 3)])
        p = consent(one)
        out = engine.forecast(one, p, [-STEP, 0, STEP])
        self.assertEqual(out["times_ms"], [BASE + STEP])
        self.assertEqual(out["total_scenarios"], 3)
        self.assertEqual(out["matched_scenarios"], 3)

    def test_one_product_may_require_separate_visits(self):
        one = merchant([(0, 0)])
        p = consent(one)
        out = engine.forecast(one, p, [-STEP, 0, STEP])
        self.assertEqual(out["total_scenarios"], 3)
        self.assertEqual(out["matched_scenarios"], 2)
        self.assertEqual(out["times_ms"], [BASE, BASE + STEP])

    def test_closing_boundary_and_fixed_consent_deadline(self):
        one = merchant([(0, 1)])
        p = consent(one, slots=2)
        p["until_ms"] = BASE + STEP + 5500
        self.assertEqual(engine.forecast(one, p, [0, STEP])["matched_scenarios"], 1)
        p["until_ms"] += 1
        self.assertEqual(engine.forecast(one, p, [0, STEP])["matched_scenarios"], 2)
        one[0]["end_ms"] = BASE + 5500
        self.assertEqual(engine.forecast(one, p, [0, STEP])["matched_scenarios"], 0)

    def test_missing_disallowed_and_invalid_rows(self):
        one = merchant([(0, 1)])
        p = consent(one)
        for rows in ([], [one[0] | {"sku": "other"}]):
            out = engine.forecast(rows, p, [0])
            self.assertEqual(
                (out["times_ms"], out["matched_scenarios"], out["total_scenarios"]),
                ([], 0, 0),
            )
        for rows, config in (
            (one + one, p),
            (one, p | {"consent": False}),
            (one, p | {"visits": True}),
        ):
            with self.assertRaises(ValueError):
                engine.forecast(rows, config, [0])

    def test_no_duplicate_weight_or_missing_nominal_scenario(self):
        rows = merchant([(1, 2)])
        p = consent(rows)
        for shifts in (
            [],
            [0, 0],
            [1],
            [-1, 1],
            [False],
            [0, 0.5],
            [0, 86400001],
            [-86400001, 0],
            [1, 0],
            list(range(10)),
        ):
            with self.subTest(shifts=shifts), self.assertRaises(ValueError):
                engine.forecast(rows, p, shifts)
        self.assertEqual(
            engine.forecast(rows, p, [-86400000, 0, 86400000])["matched_scenarios"], 1
        )


def optimal_pair(items, shifts=(0,)):
    """Explicitly score every single slot and every distinct pair by set union."""
    cover = [set() for _ in range(24)]
    for sku, (a, b) in enumerate(items):
        for d in shifts:
            for t in range(max(a + d, 0), min(b + d + 1, 24)):
                cover[t].add((sku, d))
    best = 0
    when = ()
    for i, row in enumerate(cover):
        if len(row) > best:
            best = len(row)
            when = (i,)
    for i, j in combinations(range(24), 2):
        score = len(cover[i] | cover[j])
        if score > best:
            best = score
            when = (i, j)
    return when


def regenerate():
    """Use the registered seeds and generator, not the measured planner or counters."""
    scores = {}
    for seed in (24002, 24003):
        rng = random.Random(seed)
        scores[str(seed)] = {}
        for group in ("uniform", "cluster"):
            table = {
                scene: {
                    m: Counter() for m in ("regular", "exact", "lag", "range", "oracle")
                }
                for scene in ("stable", "late", "shift", "wide")
            }
            scores[str(seed)][group] = table
            for _ in range(240):
                hotspots = rng.sample(range(24), 3)
                items = []
                for _sku in range(24):
                    if group == "uniform":
                        start = rng.randint(0, 23)
                    else:
                        start = min(
                            max(rng.choice(hotspots) + rng.randint(-1, 1), 0), 23
                        )
                    items.append((start, min(23, start + rng.randint(0, 4))))
                plans = {
                    "regular": (6, 18),
                    "exact": optimal_pair(items),
                    "lag": optimal_pair(items, (0, 1)),
                    "range": optimal_pair(items, range(-2, 3)),
                }
                for scene, delta in (
                    ("stable", 0),
                    ("late", 1),
                    ("shift", 2),
                    ("wide", 4),
                ):
                    actual = []
                    for start, finish in items:
                        offset = rng.randint(-delta, delta) if delta > 1 else delta
                        actual.append((start + offset, finish + offset))
                    plans["oracle"] = optimal_pair(actual)
                    results = {
                        method: sum(
                            any(start <= t <= end for t in points)
                            for start, end in actual
                        )
                        for method, points in plans.items()
                    }
                    ref = results["exact"]
                    for method, number in results.items():
                        table[scene][method].update(
                            hits=number,
                            carts=number,
                            visits=len(plans[method]),
                            win=int(number > ref),
                            loss=int(number < ref),
                            tie=int(number == ref),
                        )
    return scores


class JitterEvidence(unittest.TestCase):
    def setUp(self):
        self.doc = json.loads(study.FILE.read_bytes())

    def test_every_saved_cell_against_explicit_two_visit_search(self):
        observed = study.verify(self.doc)
        expected = regenerate()
        self.assertEqual(json.loads(json.dumps(expected)), observed)
        for scene in ("stable", "late", "shift", "wide"):
            aggregate = study.totals(observed, scene)
            for method, values in aggregate.items():
                calculated = Counter()
                for batch in expected.values():
                    for table in batch.values():
                        calculated.update(table[scene][method])
                self.assertEqual(values, calculated)

    def test_cost_of_assuming_unneeded_delay(self):
        scores = study.verify(self.doc)
        on_time = study.totals(scores, "stable")
        self.assertEqual(on_time["exact"]["hits"], 13378)
        self.assertEqual(on_time["range"]["hits"], 11004)
        self.assertEqual(on_time["lag"]["loss"], 510)
        self.assertEqual(on_time["range"]["loss"], 789)
        shifted = study.totals(scores, "shift")
        self.assertEqual(
            (shifted["range"]["win"], shifted["range"]["loss"]), (475, 243)
        )
        self.assertLess(shifted["range"]["hits"], shifted["oracle"]["hits"])

    def test_reject_structurally_invalid_scores(self):
        for key, value in (
            ("hits", -1),
            ("visits", 481),
            ("win", True),
            ("tie", 999),
            ("carts", 0),
            ("unknown", 0),
        ):
            doc = json.loads(study.FILE.read_bytes())
            doc["scores"]["24002"]["uniform"]["stable"]["exact"][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                study.verify(doc)

    def test_reject_missing_seed_and_changed_plan(self):
        del self.doc["scores"]["24003"]
        with self.assertRaises(ValueError):
            study.verify(self.doc)
        doc = json.loads(study.FILE.read_bytes())
        doc["sources"][1] = "stale"
        with self.assertRaises(ValueError):
            study.verify(doc)
