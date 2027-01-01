"""Replay the Store API receipts without relying on the seller's settings or markers."""

import json
import shutil
import subprocess
import unittest
from hashlib import sha256
from itertools import groupby, pairwise
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "results/measured/stamp-store.json"
PLAN = ROOT / "research/stamp-plan.ko.md"
REPORT = ROOT / "results/stamp.json"
ZONES = {"special": "63122", "default": "04524"}
METHODS = ("price", "change", "bit", "gap", "item", "stamp", "json", "full")
LIMIT = 10000


class Cart(NamedTuple):
    unit: int | None
    total: int | None
    fee: int | None


def timelines(shop, code):
    columns = {}
    unavailable = set()
    for step, frame in enumerate(shop["carts"]):
        for sku, unit, total, fee in frame[code]:
            series = columns.setdefault(sku, [])
            if len(series) != step:
                raise ValueError("Duplicate SKU or gap in recorded carts")
            if (unit, total, fee) == (None, None, None):
                unavailable.add(
                    (step, code, sku, 400, "woocommerce_rest_product_out_of_stock")
                )
                series.append(Cart(None, None, None))
            else:
                if int(unit) + int(fee) != int(total):
                    raise ValueError("Cart total disagrees with line and shipment")
                series.append(Cart(int(unit), int(total), int(fee)))
    if unavailable != {tuple(r) for r in shop["rejected"] if r[1] == code}:
        raise ValueError("Unconfirmed stockout")
    return list(columns.values())


def first_window(track):
    # Use consecutive eligible receipts, including equality at the limit.
    fit = [i for i, q in enumerate(track) if q.total is not None and q.total <= LIMIT]
    for _, run in groupby(enumerate(fit), key=lambda x: x[1] - x[0]):
        return [t for _, t in run]
    return []


def decisions(track, seen):
    # Determine which receipts can still be used from raw runs of constant fee.
    # An adjacent bit only reveals edits on received rounds. Item markers also
    # force revalidation across a gap containing any edit, including price only.
    visible = set(seen)
    changes = {t for t in range(1, len(track)) if track[t] != track[t - 1]}
    fees = {t for t in changes if track[t].fee != track[t - 1].fee}
    stockouts = {t for t in seen if track[t].unit is None}
    gap_ends = {b for a, b in pairwise(seen) if b > a + 1}
    edited_gaps = {
        b for a, b in pairwise(seen) if b > a + 1 and any(a < c <= b for c in changes)
    }
    dirty = (fees & visible) | stockouts
    forget = {
        "bit": dirty,
        "gap": dirty | gap_ends,
        "item": dirty | edited_gaps,
        "stamp": fees | stockouts,
        "json": fees | stockouts,
    }
    results = {}
    for method in METHODS:
        checks = []
        detected = -1
        for j, t in enumerate(seen):
            q = track[t]
            if q.unit is None or q.unit > LIMIT:
                continue
            if method == "change" and j and track[seen[j - 1]].unit == q.unit:
                continue
            if method == "full" and q.total > LIMIT:
                continue
            if method in forget and checks:
                last = checks[-1]
                valid = not any(last < k <= t for k in forget[method])
                if valid and q.unit + track[last].fee > LIMIT:
                    continue
            checks.append(t)
            if q.total <= LIMIT:
                detected = t
                break
        results[method] = {"detected": detected, "stepsChecked": checks}
    return results


def documents(tracks, step):
    """Construct the anonymized wire formats independently of the decision oracle."""
    rev = step + 1
    scope = ["shop", "trial", "KRW", "one"]
    rows = {tag: [] for tag in "PBISF"}
    for i, track in enumerate(tracks, 1):
        q = track[step]
        line = [f"P{i}", q.unit]
        prices = [j + 1 for j in range(step) if track[j].unit != q.unit]
        fees = [j + 1 for j in range(step) if track[j].fee != q.fee]
        # The last different value is immediately before the current run.
        last_fee = max(fees, default=0) + 1
        last_edit = max(prices + fees, default=0) + 1
        dirty = int(last_fee == rev)
        rows["P"].append(line)
        rows["B"].append([*line, dirty])
        rows["I"].append([*line, last_edit, dirty])
        rows["S"].append([*line, last_fee])
        rows["F"].append([*line, q.fee])
    titles = {
        "P": "Item Price",
        "B": "Item Price Dirty",
        "I": "Item Price LastChange Dirty",
        "S": "Item Price LastFeeChange",
        "F": "Item Price Shipping",
    }
    sizes = {}
    for method, tag in zip(METHODS, "PPBBISSF", strict=True):
        meta = ["stamp-1", tag, scope, rev, rev, 16]
        if method == "json":
            raw = json.dumps([*meta, rows[tag]], separators=(",", ":"))
        else:
            header = f"stamp-1 {tag} shop trial KRW one {rev} {rev} 16"
            lines = [
                " ".join("-" if x is None else str(x) for x in row) for row in rows[tag]
            ]
            raw = "<pre>" + "<br>".join([header, titles[tag], *lines]) + "</pre>"
        sizes[method] = len(raw.encode("ascii"))
    return sizes


def replay(tracks, seen, sizes):
    records = []
    turns = 0
    summary = {
        "n": len(tracks),
        "known": len(tracks),
        "steps": len(sizes),
        "visible": len(seen),
        "firsts": 0,
        "reachable": 0,
        "atOpen": 0,
        "policies": {},
    }
    for method in METHODS:
        summary["policies"][method] = {
            "timely": 0,
            "found": 0,
            "checks": 0,
            "ever": 0,
            "allChecks": 0,
            "bytes": sum(sizes[t][method] for t in seen),
        }
    for i, track in enumerate(tracks):
        win = first_window(track)
        first = min(set(win).intersection(seen), default=-1)
        summary["firsts"] += bool(win)
        summary["reachable"] += first >= 0
        summary["atOpen"] += bool(win) and win[0] in seen
        choices = decisions(track, seen)
        records.append(
            {
                "index": i,
                "open": win[0] if win else -1,
                "end": win[-1] + 1 if win else -1,
                "first": first,
                "decisions": choices,
            }
        )
        for method, choice in choices.items():
            hit = choice["detected"]
            paid = choice["stepsChecked"]
            counts = summary["policies"][method]
            counts["timely"] += hit >= 0 and hit == first
            counts["found"] += hit in win
            counts["ever"] += hit >= 0
            counts["checks"] += sum(not win or t <= win[-1] for t in paid)
            counts["allChecks"] += len(paid)
            turns += len(seen) if hit < 0 else seen.index(hit) + 1
    return {"records": records, "totals": summary}, turns


class StampReplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = json.loads(RAW.read_bytes())
        cls.report = json.loads(REPORT.read_bytes())
        cls.expected = {}
        cls.turns = 0
        cls.sizes = {}
        for s, shop in enumerate(cls.source["stores"]):
            for zone, code in ZONES.items():
                tracks = timelines(shop, code)
                sizes = [documents(tracks, t) for t in range(15)]
                cls.sizes[s, zone] = sizes
                for mask, seen in cls.source["masks"].items():
                    result, turns = replay(tracks, seen, sizes)
                    cls.expected[s, zone, mask] = result
                    cls.turns += turns

    def test_measured_data_and_headline_totals(self):
        self.assertEqual(self.report["source"], sha256(RAW.read_bytes()).hexdigest())
        self.assertEqual(self.report["plan"], sha256(PLAN.read_bytes()).hexdigest())
        self.assertEqual(self.source["budget"], LIMIT)
        self.assertEqual(len(self.source["stores"]), 2)
        self.assertEqual(len(self.expected), 2 * 2 * 9)
        self.assertEqual(self.turns, 14506)
        self.assertEqual(self.report["turns"], self.turns)
        self.assertEqual(self.report["stores"][0], self.report["stores"][1])

    def test_all_mask_totals_including_zero_reach_and_no_opportunity_costs(self):
        stores = self.report["stores"]
        self.assertEqual(len(stores), 2)
        for s, store in enumerate(stores):
            self.assertEqual(store.keys(), ZONES.keys())
            for zone, actual in store.items():
                self.assertEqual(actual.keys(), self.source["masks"].keys())
                for mask, tally in actual.items():
                    with self.subTest(shop=s, zone=zone, mask=mask):
                        self.assertEqual(tally, self.expected[s, zone, mask]["totals"])

    def test_a_missed_reduction_reentry_and_persistently_ineligible_item(self):
        # First store X34. Only round 1 is hidden. The next price is visible,
        # but the one-bit method waits for a second reduction after re-entry.
        gap = self.expected[0, "special", "firstGap"]["records"]
        gain = gap[0]
        self.assertEqual((gain["open"], gain["end"], gain["first"]), (1, 7, 2))
        self.assertEqual(
            gain["decisions"]["stamp"], {"detected": 2, "stepsChecked": [0, 2]}
        )
        self.assertEqual(
            gain["decisions"]["bit"], {"detected": 8, "stepsChecked": [0, 7, 8]}
        )
        self.assertEqual(gap[2]["first"], -1)  # the single flash round is gone
        self.assertEqual(gap[6]["open"], -1)  # paid shipping never qualifies
        self.assertEqual(
            gap[6]["decisions"]["change"]["stepsChecked"], [0, 2, 4, 11, 13]
        )
        # A later qualifying interval must only improve ever, not found.
        ends = self.report["stores"][0]["default"]["endpoints"]
        s = ends["policies"]["stamp"]
        self.assertEqual(
            (ends["reachable"], s["timely"], s["found"], s["ever"]), (0, 0, 0, 1)
        )
        self.assertEqual((s["checks"], s["allChecks"]), (8, 15))

    @unittest.skipUnless(shutil.which("node"), "Optional per-step JavaScript replay")
    def test_every_seller_replay_step_against_the_cart_history(self):
        # The aggregate artifact doesn't include individual traces. Obtain
        # these only on the actual side, using the recorded seller samples.
        program = """
        const {recorder,project}=require("./tools/patrol.cjs");
        const {build,compare}=require("./tools/stamp_replay.js");
        const sample=require("./results/measured/stamp-store.json");
        const output=sample.stores.map(shop=>{
          const log=recorder();
          shop.samples.forEach(log.push);
          const trace=log.finish();
          return Object.fromEntries(["default","special"].map(zone=>{
            const bundle=build(project(trace,zone));
            const perMask=Object.fromEntries(Object.entries(sample.masks).map(
              ([name,visible])=>[name,compare(bundle,visible,sample.budget).records]));
            return [zone,{sizes:bundle.sizes,perMask}];
          }));
        });
        process.stdout.write(JSON.stringify(output));
        """
        actual = json.loads(
            subprocess.check_output(["node", "-e", program], cwd=ROOT, timeout=15)
        )
        self.assertEqual(len(actual), 2)
        for s, store in enumerate(actual):
            for zone in ZONES:
                self.assertEqual(store[zone]["sizes"], self.sizes[s, zone])
                for mask in self.source["masks"]:
                    expected = self.expected[s, zone, mask]["records"]
                    recorded = store[zone]["perMask"][mask]
                    self.assertEqual(len(recorded), 8)
                    for i, r in enumerate(recorded):
                        with self.subTest(shop=s, zone=zone, mask=mask, item=i):
                            self.assertEqual(r, expected[i])


if __name__ == "__main__":
    unittest.main()
