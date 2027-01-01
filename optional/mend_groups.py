"""Counterfactual amendments and observed price-drop signals on the #98 panel."""

import argparse
import hashlib
import json
import subprocess
from functools import cache
from itertools import combinations, pairwise
from pathlib import Path

from tools.sale_times import require, unique

from . import when_groups as prior

OUT = prior.OUT.with_name("mend-groups.json")
PIN = "1a526003f951e0f92122825737d4d91793722698e4d4d9377c8a47339215d217"
PRIMARY = "8e565bf87f4ad8e06c0fea5d30ed34ca2e5b4a49551d5b5d651543e9175dece0"
END = prior.base.PERIOD
INITIAL = ("none", "exact", "before", "after", "half", "cancel")
DELAYS = {"delay1": 1, "delay3": 3}
DAYS = {"day3": 3, "day7": 7, "day12": 12}
ADDED = ("wrongBefore", "wrongAfter", "prompt")
POLICIES = ("fixed", "refresh", "partial", "inline", "future", *DELAYS, *DAYS, *ADDED)
FEEDS = ("drop", "once", "anchor")
SIGNALS = tuple(k + suffix for k in FEEDS for suffix in ("", "Next"))
FIELDS = (
    "first",
    "episode",
    "ever",
    "missing",
    "gained",
    "lost",
    "changed",
    "exhausted",
    "outside",
    "separate",
)


@cache
def candidates(cut, count):
    def priority(times):
        chain = (cut, *times, END + 1)
        return sum((b - a) ** 2 for a, b in pairwise(chain)), times[::-1]

    choices = combinations(range(cut + 1, END + 1), count)
    return tuple(prior.bits(t) for t in sorted(choices, key=priority))


def choose(cut, count, windows, plans, prompt=False):
    require(0 <= cut < END and 1 <= count <= END - cut)
    key = (cut, count, tuple(sorted(w for w in windows if w)), prompt)
    if key not in plans:
        spans = [
            prior.bits(t for t in range(cut + 1, END + 1) if l <= t < r)
            for l, r in key[2]
        ]
        starts = [1 << (l - 1) for l, _ in key[2] if cut < l <= END] if prompt else []
        best = (-1, -1)
        reachable = sum(map(bool, spans))
        for schedule in candidates(cut, count):
            score = (
                sum(bool(schedule & mask) for mask in spans),
                sum(bool(schedule & mask) for mask in starts),
            )
            if score > best:
                winner = schedule
                best = score
                if score == (reachable, len(starts)):
                    break
        plans[key] = winner
    return plans[key]


def repair(schedule, cut, observed, revision, plans, future=False, prompt=False):
    """Revision is positional. None means explicitly withdrawn, missing rows reject."""
    spent = schedule & ((1 << cut) - 1)
    remaining = schedule.bit_count() - spent.bit_count()
    if not remaining or len(revision) != len(observed):
        return schedule
    windows = [
        w
        for seen, w in zip(observed, revision, strict=True)
        if w and not seen and (not future or w[0] > cut)
    ]
    selected = spent | choose(cut, remaining, windows, plans, prompt)
    require(
        selected.bit_count() == schedule.bit_count()
        and selected & ((1 << cut) - 1) == spent
    )
    return selected


def signals(initial, readings):
    """Seller-side drop since last observation, independently of client interest."""
    last = initial
    mask = 0
    for bit, price in zip(prior.base.BITS, readings, strict=True):
        if price is not None:
            if price < last:
                mask |= bit
            last = price
    return mask


def first_below(reference, readings):
    """Emit one public crossing event, without receiving the client's threshold."""
    for bit, price in zip(prior.base.BITS, readings, strict=True):
        if price is not None and price < reference:
            return bit
    return 0


def respond(arrivals, budget):
    chosen = 0
    for t, bit in enumerate(prior.base.BITS, 1):
        if arrivals & bit or END - t + 1 == budget:
            chosen |= bit
            budget -= 1
            if not budget:
                break
    require(not budget)
    return chosen


def originals(actual, flags):
    exact = tuple(prior.interval(m) if m else None for m in actual)

    def shift(delta):
        return tuple((w[0] + delta, w[1] + delta) if w else None for w in exact)

    return {
        "none": (None,) * len(actual),
        "exact": exact,
        "before": shift(-1),
        "after": shift(1),
        "half": tuple(
            w if flag else None for w, flag in zip(exact, flags, strict=True)
        ),
        "cancel": tuple(w or (4, 5) for w in exact),
    }


def score(row, events, budget, schedule, original, exhausted=0, outside=0, separate=0):
    require(schedule.bit_count() == budget)
    for first, run, lower, missing in events:
        row[0] += bool(first & schedule)
        hit = bool(run & schedule)
        was = bool(run & original)
        row[1] += hit
        row[2] += bool(lower & schedule)
        row[3] += (missing & schedule).bit_count()
        row[4] += hit and not was
        row[5] += was and not hit
    row[6] += schedule != original
    row[7] += exhausted
    row[8] += outside
    row[9] += separate


def replay_group(table, budget, events, notices, drops, plans):
    for name, initial in notices.items():
        rows = table[name]
        old = choose(0, budget, initial, plans)
        if name == "none":
            for key in SIGNALS:
                sent = drops[key.removesuffix("Next")]
                arrivals = sent << int(key.endswith("Next"))
                chosen = respond(arrivals, budget)
                score(
                    rows[key],
                    events,
                    budget,
                    chosen,
                    old,
                    outside=(arrivals >> END).bit_count(),
                    separate=sent.bit_count(),
                )
        score(rows["fixed"], events, budget, old, old)
        first = (old & -old).bit_length()
        full = notices["exact"]
        updates = {
            "refresh": (first, initial),
            "partial": (first, full[:-1]),
            "inline": (first, full),
            "future": (first, full),
            "wrongBefore": (first, notices["before"]),
            "wrongAfter": (first, notices["after"]),
            "prompt": (first, full),
            **{k: (first + lag, full) for k, lag in DELAYS.items()},
            **{k: (cut, full) for k, cut in DAYS.items()},
        }
        for key, (cut, revision) in updates.items():
            spent = old & ((1 << cut) - 1)
            seen = [bool(lower & spent) for _, _, lower, _ in events]
            selected = repair(
                old,
                cut,
                seen,
                revision,
                plans,
                future=key == "future",
                prompt=key == "prompt",
            )
            score(
                rows[key],
                events,
                budget,
                selected,
                old,
                spent == old,
                cut > END,
                key in DAYS or key in DELAYS,
            )


def policies(name):
    return (*POLICIES, *SIGNALS) if name == "none" else POLICIES


def measure(month, catalog, days, plans):
    groups = 0
    eligible = 0
    scores = {
        str(b): {m: {p: [0] * len(FIELDS) for p in policies(m)} for m in INITIAL}
        for b in prior.BUDGETS
    }
    for group in prior.assign(month, catalog, days[15]):
        groups += 1
        events = []
        drops = dict.fromkeys(FEEDS, 0)
        for k, _ in group:
            start = days[15][k]
            readings = [d.get(k) for d in days[16:]]
            lower, missing, _ = prior.base.series(start, readings)
            changes = signals(start, readings)
            drops["drop"] |= changes
            drops["once"] |= changes & -changes
            drops["anchor"] |= first_below(days[15][k], readings)
            eligible += bool(lower)
            events.append((lower & -lower, prior.base.first_run(lower), lower, missing))
        windows = originals([e[1] for e in events], [flag for _, flag in group])
        for size, table in scores.items():
            replay_group(table, int(size), events, windows, drops, plans)
    for table in scores.values():
        for rows in table.values():
            for key, row in rows.items():
                rows[key] = dict(zip(FIELDS, row, strict=True))
    return {"groups": groups, "eligible": eligible, "scores": scores}


def compare_js(plans):
    code = """
const W=require('./tools/when.js'), fs=require('node:fs'),assert=require('node:assert/strict');
for(const [[cut,budget,rows,preferStarts],expected] of JSON.parse(fs.readFileSync(0))){
 const slots=Array.from({length:14-cut},(_,i)=>i+1+cut);
 const windows=rows.map(([l,r],i)=>['P'+i,l,r]);
 const {times}=W.plan({slots,budget,windows,preferStarts});
 assert.equal(times.reduce((m,t)=>m | (1<<(t-1)),0),expected);
}
"""
    subprocess.run(
        ["node", "-e", code],
        input=json.dumps(list(plans.items())).encode(),
        check=True,
        cwd=Path(__file__).resolve().parents[1],
        timeout=180,
    )


def build():
    plans = {}
    months = {}
    for month in prior.base.panel.prior.PINS:
        catalog, days, _ = prior.base.panel.load(month)
        months[month] = measure(month, catalog, days, plans)
        del catalog, days
    compare_js(plans)
    return verify(
        {
            "months": months,
            "total": prior.base.totals(months),
            "plans": len(plans),
            "prior": prior.PIN,
        }
    )


def verify(data):
    raw = prior.OUT.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == prior.PIN == data["prior"])
    refs = json.loads(raw)["months"]
    require(data["total"] == prior.base.totals(data["months"]) and data["plans"] > 0)
    require(set(data["months"]) == set(refs))
    for month, row in data["months"].items():
        ref = refs[month]
        n = row["groups"]
        count = row["eligible"]
        require(n == ref["groups"] and count == ref["eligible"])
        require(set(row["scores"]) == set(ref["scores"]))
        for size, table in row["scores"].items():
            require(set(table) == set(INITIAL))
            bounds = ref["scores"][size]
            for name, rows in table.items():
                require(set(rows) == set(policies(name)))
                old = rows["fixed"]
                if name != "cancel":
                    require(all(old[k] == bounds[name][k] for k in FIELDS[:4]))
                for k, a in rows.items():
                    require(set(a) == set(FIELDS))
                    require(0 <= a["first"] <= a["episode"] <= a["ever"] <= count)
                    require(a["missing"] <= 5 * n * int(size))
                    require(a["episode"] <= bounds["exact"]["episode"])
                    require(a["first"] <= bounds["starts"]["first"])
                    require(a["episode"] == old["episode"] + a["gained"] - a["lost"])
                    require(a["gained"] + a["lost"] <= 5 * a["changed"] <= 5 * n)
                    require(a["outside"] <= a["separate"])
                    if k in SIGNALS:
                        feed = k.removesuffix("Next")
                        require(a["separate"] == rows[feed]["separate"] <= END * n)
                        if feed != "drop":
                            require(
                                a["separate"] <= min(5 * n, rows["drop"]["separate"])
                            )
                        continue
                    require(a["separate"] == (n if k in DAYS or k in DELAYS else 0))
                    require(a["changed"] + a["exhausted"] <= n)
                    if k in ("fixed", "partial"):
                        require(a["changed"] == 0)
                    if k in ("inline", *DELAYS, *DAYS):
                        require(a["episode"] >= old["episode"])
                    if k in ("inline", "future", "partial", "refresh", *ADDED):
                        require(a["exhausted"] == (n if size == "1" else 0))
                require(rows["prompt"]["episode"] == rows["inline"]["episode"])
                require(rows["prompt"]["first"] >= rows["inline"]["first"])
                if name == "none":
                    for feed in ("drop", "anchor"):
                        a = rows[feed]
                        require(a["first"] == a["episode"] == a["ever"])
                    require(rows["anchor"]["separate"] <= count)
    original = json.loads(json.dumps(data))
    # Preserve the first run's cache size before adding further scenarios.
    require(original["plans"] >= 184166)
    original["plans"] = 184166
    for row in [original["total"], *original["months"].values()]:
        for table in row["scores"].values():
            for entries in table.values():
                for k in (*ADDED, *SIGNALS[2:]):
                    entries.pop(k, None)
    require(
        hashlib.sha256(
            (json.dumps(original, sort_keys=True, indent=2) + "\n").encode()
        ).hexdigest()
        == PRIMARY
    )
    return data


def main():
    p = argparse.ArgumentParser(description=__doc__)
    group = p.add_mutually_exclusive_group()
    group.add_argument("--record", action="store_true")
    group.add_argument("--replay", action="store_true")
    args = p.parse_args()
    if args.record:
        OUT.write_text(json.dumps(build(), sort_keys=True, indent=2) + "\n")
    raw = OUT.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if not args.record:
        require(digest == PIN)
    data = verify(json.loads(raw, object_pairs_hook=unique))
    if args.replay:
        require(build() == data)
    print("Mend groups", digest, data["total"]["groups"], data["plans"])


if __name__ == "__main__":
    main()
