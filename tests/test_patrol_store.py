"""Cross-check every observed fee against the preregistered states and fresh carts."""

import json
import shutil
import subprocess
import unittest
from collections import Counter
from hashlib import sha256
from itertools import pairwise
from statistics import median

from optional import patrol_store as source
from tools.sale_times import Invalid

PIN = "d86ee15befcbc8a628897d8c60cc9e3774d7b57aa2a0869a6358360b0c38d00d"
REGIONS = ("04524", "63122")
PRODUCTS = tuple(range(34, 42))


def settings(step):
    # One-based rows in the original plan. The second store visits them backwards.
    common = {23: 263, 24: 262}.get(step, 301)
    specific = {6: 301, 7: 262, 8: 263}.get(step, 0)
    mainland = 9740 if step in (20, 21) else 20000
    remote = {18: 9739, 19: 9740, 20: 9740}.get(step, 20000)
    return {"default": [common, common, mainland], "63122": [301, specific, remote]}


def product(step, i):
    assigned = i == (37 if step in (1, 2, 3, 26) else 38)
    if (step, i) in ((10, 38), (15, 40)):
        return [f"X{i}", None, None, assigned]
    price = 9700 + i
    if i == 40:
        price = {12: 9699, 13: 9700, 14: 9698, 15: 9698, 16: 9698}.get(step, 9740)
    return [f"X{i}", str(price), "11000", assigned]


def receipt(step, i, pc):
    sku, unit, _, member = product(step, i)
    if unit is None:
        return [sku, None, None, None]
    costs = settings(step)["default" if pc == "04524" else "63122"]
    fee = costs[int(member)] if int(unit) < costs[-1] else 0
    return [sku, unit, str(int(unit) + fee), str(fee)]


def transitions(records, cap=10000):
    qualifies = [r[2] is not None and int(r[2]) <= cap for r in records]
    entry = qualifies.index(True) if any(qualifies) else -1
    if entry < 0:
        kind = "never"
    elif entry == 0:
        kind = "start"
    elif records[entry - 1][1] is None:
        kind = "listed"
    elif records[entry][1] == records[entry - 1][1]:
        kind = "shipping"
    elif records[entry][3] == records[entry - 1][3]:
        kind = "unit"
    else:
        kind = "both"
    exits = sum(a and not b for a, b in pairwise(qualifies))
    repeats = sum(b and not a for a, b in pairwise(qualifies)) - int(entry > 0)
    return [entry, kind, exits, repeats]


def shipping_bands(records):
    # At every integer budget in the observed range, use only actual guest
    # totals to find the first match. Group by the observation where it occurs.
    amounts = [int(row[2]) for row in records if row[2] is not None]
    matches = {}
    for cap in range(min(amounts) - 1, max(amounts) + 2):
        i, kind, _, _ = transitions(records, cap)
        if kind == "shipping":
            matches.setdefault(i, []).append(cap)
    result = []
    for i, caps in sorted(matches.items()):
        if caps != list(range(caps[0], caps[-1] + 1)):
            raise AssertionError("Noncontiguous first-match range.")
        result.append([i, caps[0], caps[-1]])
    return result


class PatrolStore(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw = source.OUT.read_bytes()
        cls.digest = sha256(raw).hexdigest()
        cls.data = json.loads(raw)
        cls.stores = cls.data["stores"]

    def test_pinned_plan_and_independent_stores(self):
        self.assertEqual(self.digest, PIN)
        self.assertEqual(
            self.data["plan"], sha256(source.PLAN.read_bytes()).hexdigest()
        )
        self.assertEqual(self.data["budget"], 10000)
        a, b = self.stores
        self.assertEqual(a["versions"], b["versions"])
        self.assertEqual(a["node"], b["node"])
        self.assertEqual(a["versions"]["wordpress"], "7.2")
        self.assertEqual(a["versions"]["woocommerce"], "11.4.1")
        self.assertEqual(a["steps"], b["steps"][::-1])
        self.assertEqual(a["carts"], b["carts"][::-1])
        for i, d in enumerate(self.stores):
            self.assertIs(d["reverse"], bool(i))
            self.assertEqual(d["orders"], 0)
            self.assertEqual(len(set(d["steps"])), 26)
            for key in ("samples", "carts", "timing"):
                self.assertEqual(len(d[key]), 26)

    def test_saved_states_cart_rows_and_specific_refusals(self):
        for store in self.stores:
            denied = []
            for n, (_, _, raw) in enumerate(store["samples"]):
                step = 26 - n if store["reverse"] else n + 1
                with self.subTest(reverse=store["reverse"], step=step):
                    self.assertEqual(
                        raw,
                        {
                            "items": [product(step, i) for i in PRODUCTS],
                            "zones": settings(step),
                        },
                    )
                    self.assertEqual(set(store["carts"][n]), set(REGIONS))
                    for pc in REGIONS:
                        rows = store["carts"][n][pc]
                        self.assertEqual(rows, [receipt(step, i, pc) for i in PRODUCTS])
                        denied.extend(
                            [n, pc, sku, 400, "woocommerce_rest_product_out_of_stock"]
                            for sku, p, _, _ in rows
                            if p is None
                        )
            self.assertEqual(denied, store["rejected"])
            self.assertEqual(len(denied), 4)

    def test_no_interleaved_edits_and_observed_command_time(self):
        previous = 0
        durations = []
        intervals = []
        for store in self.stores:
            samples = store["samples"]
            for (start, end, _), t in zip(samples, store["timing"], strict=True):
                self.assertTrue(
                    previous <= t["start"] < t["applied"] <= start < end <= t["sampled"]
                )
                for pc in REGIONS:
                    a, b = t[pc]
                    self.assertTrue(t["sampled"] <= a < b)
                    previous = max(previous, b)
                durations.append(end - start)
            intervals.extend(right[0] - left[0] for left, right in pairwise(samples))
        self.assertEqual(
            (len(durations), min(durations), median(durations), max(durations)),
            (52, 682, 935, 1229),
        )
        self.assertEqual(
            (len(intervals), min(intervals), median(intervals), max(intervals)),
            (50, 1150, 1599, 1952),
        )

    def test_first_entry_and_repeat_by_raw_cart_total(self):
        for n, store in enumerate(self.stores):
            summary = Counter()
            for pc in REGIONS:
                for index in range(8):
                    records = [step[pc][index] for step in store["carts"]]
                    _, kind, exits, repeated = transitions(records)
                    summary[kind] += 1
                    summary["lost"] += exits
                    summary["back"] += repeated
                    summary["hits"] += sum(
                        r[2] is not None and int(r[2]) <= 10000 for r in records
                    )
            self.assertEqual(
                summary,
                Counter(
                    start=1,
                    never=4,
                    hits=49,
                    lost=21,
                    back=10,
                    shipping=11 if n else 9,
                    unit=0 if n else 2,
                ),
            )
        result = source.check(self.data)
        self.assertEqual((result["samples"], result["carts"]), (52, 832))
        self.assertEqual(
            result["flow"],
            [
                {
                    "hits": 49,
                    "initial": 1,
                    "first": 11,
                    "lost": 21,
                    "back": 10,
                    "never": 4,
                }
            ]
            * 2,
        )

    @unittest.skipUnless(shutil.which("node"), "Optional local JavaScript audit")
    def test_anonymous_replay_and_all_product_transitions(self):
        code = """
        const fs=require("node:fs");
        const {recorder,project,audit}=require("./tools/patrol.cjs");
        const source=JSON.parse(fs.readFileSync(0, "utf8"));
        const r=recorder();
        source.forEach(row=>r.push(row));
        const trace=r.finish();
        const result=["default","special"].map(zone=>{
          const frames=project(trace,zone);
          const matches=[9999,10000,10001].map(cap=>
            audit(frames,cap).items.map(x=>[x.first,x.kind,x.exits,x.repeat]));
          const bands=audit(frames,10000).items.map(x=>x.bands);
          return {matches,bands};
        });
        console.log(JSON.stringify([trace,result]));
        """
        for store in self.stores:
            output = subprocess.check_output(
                [shutil.which("node"), "-e", code],
                input=json.dumps(store["samples"]),
                cwd=source.ROOT,
                text=True,
                timeout=10,
            )
            trace, replay = json.loads(output)
            self.assertEqual(trace[0], "patrol-1")
            base = store["samples"][0][0]
            for row, (start, end, _), carts in zip(
                trace[1], store["samples"], store["carts"], strict=True
            ):
                expected = []
                for local, remote in zip(carts["04524"], carts["63122"], strict=True):
                    expected.append(
                        None
                        if local[1] is None
                        else [int(local[1]), int(remote[3]), int(local[3])]
                    )
                self.assertEqual(row, [start - base, end - base, expected])
            for k, pc in enumerate(REGIONS):
                records = [[r[pc][i] for r in store["carts"]] for i in range(8)]
                for j, cap in enumerate((9999, 10000, 10001)):
                    self.assertEqual(
                        replay[k]["matches"][j], [transitions(r, cap) for r in records]
                    )
                self.assertEqual(
                    replay[k]["bands"], [shipping_bands(r) for r in records]
                )

    def test_inconsistent_evidence_rejected(self):
        for edit in ("total", "reason", "ordering"):
            data = json.loads(source.OUT.read_bytes())
            d = data["stores"][1]
            if edit == "total":
                d["carts"][0]["63122"][0][2] = "9999"
            elif edit == "reason":
                d["rejected"][0][-1] = "other"
            else:
                d["timing"][2]["applied"] = d["samples"][2][1]
            with self.assertRaises(Invalid):
                source.check(data)
