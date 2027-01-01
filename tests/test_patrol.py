"""Independently reconstruct Patrol summaries from the recorded guest carts."""

import json
import unittest
from collections import Counter
from hashlib import sha256
from itertools import groupby
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "results/measured/patrol-store.json"
PLAN = ROOT / "research/patrol-plan.ko.md"
REPORT = ROOT / "results/patrol.json"
PIN = "534badfc375e398e843fcc51347383ce55d0ae5ea744c75cdfeb516ef7895336"
CODES = {"special": "63122", "default": "04524"}
LIMITS = (9999, 10000, 10001)


class Quote(NamedTuple):
    unit: int
    total: int
    fee: int


def tracks(store, zone):
    frames = []
    for step, cart in enumerate(store["carts"]):
        frame = []
        for sku, p, total, fee in cart[CODES[zone]]:
            if p is None:
                if [
                    step,
                    CODES[zone],
                    sku,
                    400,
                    "woocommerce_rest_product_out_of_stock",
                ] not in store["rejected"]:
                    raise ValueError(
                        "An absent price alone does not establish a stockout."
                    )
                frame.append(None)
            else:
                frame.append(Quote(int(p), int(total), int(fee)))
        frames.append(frame)
    return list(zip(*frames, strict=True))


def first(track, budget):
    return next((i for i, q in enumerate(track) if q and q.total <= budget), None)


def cause(track, hit):
    if hit is None:
        return "never"
    if hit == 0:
        return "start"
    old, new = track[hit - 1 : hit + 1]
    if old is None:
        return "listed"
    if old.unit == new.unit:
        return "shipping"
    return "unit" if old.fee == new.fee else "both"


def strategy(track, budget, method):
    # Candidate times are inferred from the observed charges. The signal arm
    # may reuse a paid quote only within one uninterrupted constant-fee run.
    times = []
    if method == "flag":
        for fee, block in groupby(
            enumerate(track), key=lambda x: x[1].fee if x[1] else None
        ):
            if fee is None:
                continue
            have_quote = False
            for i, q in block:
                if q.unit > budget:
                    continue
                if not have_quote or q.total <= budget:
                    times.append(i)
                    have_quote = True
    else:
        for i, q in enumerate(track):
            if q is None or q.unit > budget:
                continue
            if method == "complete":
                if q.total <= budget:
                    times.append(i)
            elif i == 0 or track[i - 1] is None or q.unit != track[i - 1].unit:
                times.append(i)
    checks = 0
    for i in times[:1] if method == "once" else times:
        checks += 1
        if track[i].total <= budget:
            return checks, i
    return checks, None


def cost(items, budget, method):
    results = [strategy(track, budget, method) for track in items]
    return {
        "checks": sum(n for n, _ in results),
        "found": sum(i is not None for n, i in results),
        "timely": sum(
            i is not None and i == first(track, budget)
            for track, (_, i) in zip(items, results, strict=True)
        ),
    }


def cadence(items, budget, stride):
    phases = []
    for phase in range(stride):
        chosen = [first(track[phase::stride], budget) for track in items]
        phases.append(
            {
                "found": sum(hit is not None for hit in chosen),
                "timely": sum(
                    hit is not None and phase + stride * hit == first(track, budget)
                    for track, hit in zip(items, chosen, strict=True)
                ),
            }
        )
    return phases


def best(items, budget):
    opportunities = [first(track, budget) for track in items]
    fixed = []
    for step, quotes in enumerate(zip(*items, strict=True)):
        fixed.append(
            {
                "step": step,
                "checks": sum(q is not None and q.unit <= budget for q in quotes),
                "found": sum(q is not None and q.total <= budget for q in quotes),
                "timely": opportunities.count(step),
            }
        )
    # max retains the first equal value, regardless of the number on time.
    return max(fixed, key=lambda row: row["found"])


def metrics(items, budget):
    tally = Counter(
        dict.fromkeys(
            ("start", "listed", "shipping", "unit", "both", "never", "unknown"), 0
        )
    )
    exits = repeat = bands = edits = 0
    for track in items:
        hit = first(track, budget)
        tally[cause(track, hit)] += 1
        # A first-hit classification can change only at an observed total.
        thresholds = {q.total for q in track if q}
        bands += any(cause(track, first(track, t)) == "shipping" for t in thresholds)
        intervals = [
            status
            for status, _ in groupby(q is not None and q.total <= budget for q in track)
        ]
        exits += sum(intervals[:-1])
        repeat += max(0, sum(intervals) - 1)
        edits += sum(1 for _ in groupby(track)) - 1
    return {
        "size": len(items),
        "known": len(items),
        "steps": len(items[0]),
        "firsts": len(items) - tally["never"],
        "tally": dict(tally),
        "exits": exits,
        "repeat": repeat,
        "edits": edits,
        "anyBudget": bands,
    }


class Patrol(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.store = json.loads(SAMPLE.read_bytes())
        cls.result = json.loads(REPORT.read_bytes())
        cls.rows = list(zip(cls.store["stores"], cls.result["stores"], strict=True))

    def test_source_plan_chronology_and_832_receipts(self):
        self.assertEqual(sha256(REPORT.read_bytes()).hexdigest(), PIN)
        self.assertEqual(self.result["plan"], sha256(PLAN.read_bytes()).hexdigest())
        self.assertEqual(self.result["source"], sha256(SAMPLE.read_bytes()).hexdigest())
        self.assertEqual(self.result["budget"], 10000)
        self.assertEqual(self.store["budget"], 10000)
        self.assertEqual(len(self.rows), 2)
        front, back = self.store["stores"]
        self.assertEqual(front["steps"], back["steps"][::-1])
        self.assertEqual(front["carts"], back["carts"][::-1])
        cells = previous = 0
        for idx, (store, result) in enumerate(self.rows):
            self.assertIs(result["reverse"], bool(idx))
            self.assertIs(store["reverse"], bool(idx))
            self.assertEqual(store["orders"], 0)
            self.assertEqual(len(store["carts"]), 26)
            self.assertEqual(set(result["budgets"]), set(map(str, LIMITS)))
            unavailable = []
            for i, (sample, carts, timing) in enumerate(
                zip(store["samples"], store["carts"], store["timing"], strict=True)
            ):
                start, end, _ = sample
                self.assertTrue(
                    previous
                    <= timing["start"]
                    < timing["applied"]
                    <= start
                    < end
                    <= timing["sampled"]
                )
                self.assertEqual(set(carts), set(CODES.values()))
                for code, rows in carts.items():
                    a, b = timing[code]
                    self.assertTrue(timing["sampled"] <= a < b)
                    previous = max(previous, b)
                    self.assertEqual(
                        [q[0] for q in rows], [f"X{k}" for k in range(34, 42)]
                    )
                    for sku, unit, total, fee in rows:
                        cells += 1
                        if unit is None:
                            self.assertEqual((total, fee), (None, None))
                            unavailable.append(
                                [
                                    i,
                                    code,
                                    sku,
                                    400,
                                    "woocommerce_rest_product_out_of_stock",
                                ]
                            )
                        else:
                            self.assertTrue(0 < int(unit) < 11000 and int(fee) >= 0)
                            self.assertEqual(int(unit) + int(fee), int(total))
            self.assertCountEqual(unavailable, store["rejected"])
            self.assertEqual(len(unavailable), 4)
        self.assertEqual(cells, 832)

    def test_first_eligibility_exits_reentry_and_budget_intervals(self):
        for store, result in self.rows:
            for limit in LIMITS:
                for zone in CODES:
                    reported = result["budgets"][str(limit)][zone]
                    truth = metrics(tracks(store, zone), limit)
                    self.assertEqual({k: reported[k] for k in truth}, truth)

    def test_four_strategies_and_all_sampling_phases(self):
        for store, result in self.rows:
            for limit in LIMITS:
                for zone in CODES:
                    items = tracks(store, zone)
                    reported = result["budgets"][str(limit)][zone]
                    with self.subTest(reverse=store["reverse"], limit=limit, zone=zone):
                        for method in ("once", "changes", "complete", "flag"):
                            self.assertEqual(
                                reported[method], cost(items, limit, method)
                            )
                        self.assertEqual(
                            reported["cadence"],
                            {str(k): cadence(items, limit, k) for k in (2, 4, 8)},
                        )
                        for phases in reported["cadence"].values():
                            self.assertEqual(
                                sum(r["timely"] for r in phases), reported["firsts"]
                            )

    def test_one_shared_step_vs_best_step_per_zone(self):
        for store, result in self.rows:
            for limit in LIMITS:
                report = result["budgets"][str(limit)]
                choices = {zone: best(tracks(store, zone), limit) for zone in CODES}
                for zone, choice in choices.items():
                    self.assertEqual(report[zone]["best"], choice)
                independent = {"steps": {k: v["step"] for k, v in choices.items()}}
                for field in ("checks", "found", "timely"):
                    independent[field] = sum(v[field] for v in choices.values())
                shared = best(
                    tracks(store, "special") + tracks(store, "default"), limit
                )
                self.assertEqual(report["independentBest"], independent)
                self.assertEqual(report["sharedBest"], shared)
                self.assertLess(shared["found"], independent["found"])
