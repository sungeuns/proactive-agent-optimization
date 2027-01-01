"""Rung's one-attempt decision oracle, calculated from guest receipts only."""

import json
import shutil
import subprocess
import unittest
from hashlib import sha256
from itertools import groupby
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "results/measured/rung-store.json"
REPORT = ROOT / "results/rung.json"
PLAN = ROOT / "research/rung-plan.ko.md"
PIN = "c46462e12fec5ade5f1ea0ec71ddcb5b7aa66a39b58b38376ed8f5d18365ae3f"
REGIONS = {"default": "04524", "special": "63122"}
SIZES = (100, 500, 1000)
BUDGETS = (9499, 9500, 9501, 9600, 9750, 9900, 9999, 10000, 10001, 10030)
MASKS = {
    "all": list(range(16)),
    "miss": [0, *range(2, 16)],
    "alternate": list(range(0, 16, 2)),
    "sparse": [0, 4, 8, 12],
}
MODES = (
    "price",
    "wait",
    "move",
    "free",
    "feeSafe",
    "feePossible",
    "totalSafe",
    "totalPossible",
    "totalJSON",
    "full",
)


class Receipt(NamedTuple):
    unit: int | None
    total: int | None
    fee: int | None


def receipts(store, postcode):
    ids = [f"X{i}" for i in range(34, 42)]
    tracks = {k: [] for k in ids}
    denied = []
    for t, frame in enumerate(store["carts"]):
        if [row[0] for row in frame[postcode]] != ids:
            raise ValueError("Missing item, reordered or duplicate receipt")
        for sku, p, total, fee in frame[postcode]:
            if p is None and total is None and fee is None:
                denied.append(
                    [t, postcode, sku, 400, "woocommerce_rest_product_out_of_stock"]
                )
                row = Receipt(None, None, None)
            else:
                row = Receipt(int(p), int(total), int(fee))
                if row.unit + row.fee != row.total or row.fee < 0:
                    raise ValueError("Unexpected cart arithmetic")
            tracks[sku].append(row)
    if (
        denied != [r for r in store["rejected"] if r[1] == postcode]
        or len(store["carts"]) != 16
    ):
        raise ValueError("Unverified stockout or wrong duration")
    return list(tracks.values())


def disclosure(tracks, seen, size):
    # Enumerate possible fees. An observer with a separate, reliable way to
    # identify an uninterrupted fee run may intersect offers within that run.
    risk = {"offers": 0, "single": 0, "withHistory": 0}
    for track in tracks:
        for fee, run in groupby(range(16), key=lambda t, track=track: track[t].fee):
            if fee is None:
                continue
            history = None
            for t in run:
                if t not in seen:
                    continue
                p, total, _ = track[t]
                cap = total + (-total) % size
                possible = set(range(max(0, cap - p - size + 1), cap - p + 1))
                history = possible if history is None else history & possible
                if fee not in history:
                    raise ValueError("Exposed range rules out the observed fee")
                risk["offers"] += 1
                risk["single"] += len(possible) == 1
                risk["withHistory"] += len(history) == 1
    return risk


def attempts(track, seen, size, budget):
    # Compare receipts against floor-rounded budgets. A move can include an
    # unobserved change and restoration of a fee, or a visible change of unit.
    taken = dict.fromkeys(MODES, -1)
    for i, t in enumerate(seen):
        p, total, fee = track[t]
        if p is None or p > budget:
            continue
        room = budget - p
        previous = seen[i - 1] if i else t
        moved = track[previous].unit != p or any(
            q.fee != fee for q in track[previous:t]
        )
        safe = total <= budget - budget % size
        choices = {
            "price": True,
            "wait": i > 0,
            "move": moved,
            "free": fee == 0,
            "feeSafe": fee <= room - room % size,
            "feePossible": fee == 0 or ((fee - 1) // size) * size < room,
            "totalSafe": safe,
            "totalPossible": ((total - 1) // size) * size < budget,
            "totalJSON": safe,
            "full": total <= budget,
        }
        for mode, go in choices.items():
            if go and taken[mode] < 0:
                taken[mode] = t
    return taken


def evaluate(tracks, seen, size, budget, risk):
    fields = ["checks", "timely", "found", "spentEarly", "over", "allChecks", "ever"]
    counts = {k: dict.fromkeys(fields, 0) for k in MODES}
    totals = {
        "n": 8,
        "known": 8,
        "steps": 16,
        "visible": len(seen),
        "firsts": 0,
        "atOpen": 0,
        "reachable": 0,
        "policies": counts,
        "disclosure": risk,
    }
    records = []
    turns = 0
    for j, track in enumerate(tracks):
        fit = {
            t
            for t, row in enumerate(track)
            if row.total is not None and row.total <= budget
        }
        runs = groupby(range(16), key=fit.__contains__)
        window = next((list(run) for eligible, run in runs if eligible), [])
        start = window[0] if window else -1
        end = window[-1] + 1 if window else -1
        first = min(set(window).intersection(seen), default=-1)
        totals["firsts"] += bool(window)
        totals["atOpen"] += start in seen
        totals["reachable"] += first >= 0
        choices = attempts(track, seen, size, budget)
        records.append(
            {"index": j, "open": start, "end": end, "first": first, "attempts": choices}
        )
        for mode, t in choices.items():
            turns += len(seen) if t < 0 else seen.index(t) + 1
            if t < 0:
                continue
            c = counts[mode]
            c["allChecks"] += 1
            c["ever"] += t in fit
            c["checks"] += not window or t < end
            c["found"] += t in window
            c["timely"] += t == first
            c["over"] += not window or t < start
            c["spentEarly"] += first >= 0 and t < start
    return totals, records, turns


class RungReplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = json.loads(RAW.read_bytes())
        cls.result = json.loads(REPORT.read_bytes())
        cls.groups = {}
        cls.turns = 0
        for i, shop in enumerate(cls.raw["stores"]):
            for zone, pc in REGIONS.items():
                tracks = receipts(shop, pc)
                for g in SIZES:
                    for mask, seen in MASKS.items():
                        risk = disclosure(tracks, seen, g)
                        for b in BUDGETS:
                            tally, records, turns = evaluate(tracks, seen, g, b, risk)
                            cls.groups[i, zone, g, mask, b] = (tally, records)
                            cls.turns += turns

    def test_experiment_identity_and_all_paths(self):
        self.assertEqual(sha256(REPORT.read_bytes()).hexdigest(), PIN)
        self.assertEqual(self.result["source"], sha256(RAW.read_bytes()).hexdigest())
        self.assertEqual(self.result["plan"], sha256(PLAN.read_bytes()).hexdigest())
        self.assertEqual(self.raw["budgets"], list(BUDGETS))
        self.assertEqual(self.raw["quanta"], list(SIZES))
        self.assertEqual(len(self.groups), 2 * 2 * 3 * 4 * 10)
        self.assertEqual(self.result["paths"], len(self.groups) * 8 * len(MODES))
        self.assertEqual(self.turns, 265734)
        self.assertEqual(self.result["turns"], self.turns)
        a, b = self.result["stores"]
        self.assertEqual(a, b)

    def test_every_window_cost_and_inference_count(self):
        for i, store in enumerate(self.result["stores"]):
            self.assertEqual(store.keys(), REGIONS.keys())
            for zone, steps in store.items():
                self.assertEqual(set(steps), set(map(str, SIZES)))
                for size, patterns in steps.items():
                    self.assertEqual(patterns.keys(), MASKS.keys())
                    for mask, limits in patterns.items():
                        self.assertEqual(set(limits), set(map(str, BUDGETS)))
                        for b, tally in limits.items():
                            key = (i, zone, int(size), mask, int(b))
                            with self.subTest(key=key):
                                self.assertEqual(tally, self.groups[key][0])
                                methods = tally["policies"]
                                self.assertEqual(
                                    methods["full"]["timely"], tally["reachable"]
                                )
                                if int(b) % int(size) == 0:
                                    for method in (
                                        "totalSafe",
                                        "totalPossible",
                                        "totalJSON",
                                    ):
                                        self.assertEqual(
                                            methods[method], methods["full"]
                                        )

    def test_primary_missed_second_round_and_one_won_counterexample(self):
        def aggregate(limit, mode):
            values = [
                self.groups[0, zone, 500, "miss", limit][0]["policies"][mode]
                for zone in REGIONS
            ]
            return tuple(
                sum(p[key] for p in values)
                for key in ("timely", "found", "spentEarly", "ever")
            )

        self.assertEqual(aggregate(10000, "totalSafe"), (13, 13, 0, 13))
        self.assertEqual(aggregate(10000, "price"), (0, 0, 13, 0))
        self.assertEqual(aggregate(9999, "totalSafe"), (0, 2, 0, 6))
        self.assertEqual(aggregate(9999, "totalPossible"), (4, 4, 7, 4))
        self.assertEqual(aggregate(9999, "full"), (11, 11, 0, 11))
        totals, rows = self.groups[0, "special", 500, "miss", 10000]
        self.assertEqual(
            totals["disclosure"], {"offers": 119, "single": 3, "withHistory": 21}
        )
        self.assertEqual(
            (rows[0]["open"], rows[0]["first"], rows[0]["attempts"]["totalSafe"]),
            (1, 2, 2),
        )
        self.assertEqual((rows[3]["open"], rows[3]["end"]), (3, 4))
        self.assertEqual(rows[7]["open"], -1)
        self.assertEqual(
            self.groups[0, "special", 500, "alternate", 10000][1][3]["first"], -1
        )

    @unittest.skipUnless(
        shutil.which("node"), "Optional individual public-document replay"
    )
    def test_every_attempt_and_window_against_public_document_decoder(self):
        program = """
        const sample=require("./results/measured/rung-store.json");
        const P=require("./tools/patrol.cjs"), U=require("./tools/rung_study.js");
        const output=[];
        for(const [i,shop] of sample.stores.entries()){
          const log=P.recorder();
          shop.samples.forEach(log.push);
          for(const zone of ["special","default"]) for(const g of sample.quanta) {
            const frames=P.project(log.finish(),zone), bundle=U.build(frames,g);
            for(const mask of ["all","miss","alternate","sparse"]){
              const seen=U.visible(frames.length,mask);
              for(const b of sample.budgets){
                output.push([[i,zone,g,mask,b],seen,U.compare(bundle,seen,b).records]);
              }
            }
          }
        }
        process.stdout.write(JSON.stringify(output));
        """
        actual = json.loads(
            subprocess.check_output(["node", "-e", program], cwd=ROOT, timeout=20)
        )
        self.assertEqual(len(actual), len(self.groups))
        self.assertEqual({tuple(k) for k, _, _ in actual}, set(self.groups))
        for key, seen, records in actual:
            with self.subTest(key=key):
                self.assertEqual(seen, MASKS[key[3]])
                self.assertEqual(records, self.groups[tuple(key)][1])
