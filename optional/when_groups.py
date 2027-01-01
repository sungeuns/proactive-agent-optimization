"""One visit reads five observed listings. These notices are counterfactual."""

import argparse
import hashlib
import json
import subprocess
from collections import Counter, defaultdict
from itertools import combinations, pairwise
from pathlib import Path

from tools.sale_times import require, unique

from . import when_panel as base

OUT = base.OUT.with_name("when-groups.json")
PIN = "807f28cfa0e91d0999fb220d8cc3a116806c811237b3f4c1ce077e63ea245c5d"
PRIMARY = "5da19986c60cefe2c94866267982f8ffdd89923655958774ba87c3932c6cb399"
DATES = range(1, 15)
BUDGETS = (1, 2, 4)
MODES = (
    "none",
    "early",
    "middle",
    "exact",
    "greedy",
    "starts",
    "half",
    "before",
    "after",
    "exactPrompt",
    "halfPrompt",
    "beforePrompt",
    "afterPrompt",
)
FIELDS = ("first", "episode", "ever", "missing", "better", "equal", "worse")


def priority(times):
    chain = (0, *times, 15)
    return sum((b - a) ** 2 for a, b in pairwise(chain)), times[::-1]


def bits(times):
    return sum(1 << (t - 1) for t in times)


PLANS = {
    n: [bits(t) for t in sorted(combinations(DATES, n), key=priority)] for n in BUDGETS
}


def interval(mask):
    require(mask > 0)
    return (mask & -mask).bit_length(), mask.bit_length() + 1


def solutions(windows):
    spans = [bits(t for t in DATES if l <= t < r) for l, r in windows]
    spans = [s for s in spans if s]
    starts = [1 << (l - 1) for l, _ in windows if l in DATES]
    plain = []
    prompt = []
    for n in BUDGETS:
        best = -1
        fast = -1
        for plan in PLANS[n]:
            score = sum(bool(m & plan) for m in spans)
            if score < best:
                continue
            first = sum(bool(m & plan) for m in starts)
            if score > best:
                winner = plan
                best = score
                fast = -1
            if first > fast:
                fast = first
                early = plan
            if fast == len(spans):
                break
        plain.append(winner)
        prompt.append(early)
    return tuple(plain), tuple(prompt)


def solve(windows):
    return solutions(windows)[0]


def greedy(runs):
    left = [m for m in runs if m]
    chosen = 0
    out = []
    for n in BUDGETS:
        while chosen.bit_count() < n:
            new = max(
                (b for b in base.BITS if not chosen & b),
                key=lambda b: sum(bool(b & m) for m in left),
            )
            chosen |= new
            left = [m for m in left if not m & new]
        out.append(chosen)
    return tuple(out)


def assign(month, catalog, registration):
    stores = defaultdict(list)
    for key in registration:
        s, i = catalog[key]
        digest = hashlib.sha256(f"when-groups/{month}/{s}/{i}".encode("ascii")).digest()
        stores[s].append((digest, key))
    for s in sorted(stores):
        group = stores[s]
        group.sort()
        for start in range(0, len(group) - 4, 5):
            yield tuple((k, d[-1] % 2 == 0) for d, k in group[start : start + 5])


def schedules(runs, flags, cache):
    all_windows = [
        (interval(m), flag) for m, flag in zip(runs, flags, strict=True) if m
    ]

    def via(windows, prompt=False):
        key = tuple(sorted(windows))
        if key not in cache:
            cache[key] = solutions(key)
        return cache[key][int(prompt)]

    return {
        "none": via(()),
        "early": tuple(base.fixed(n)[0] for n in BUDGETS),
        "middle": tuple(base.fixed(n)[1] for n in BUDGETS),
        "exact": via(w for w, _ in all_windows),
        "greedy": greedy(runs),
        "starts": via((l, l + 1) for (l, _), _ in all_windows),
        "half": via(w for w, flag in all_windows if flag),
        "before": via((l - 1, r - 1) for (l, r), _ in all_windows),
        "after": via((l + 1, r + 1) for (l, r), _ in all_windows),
        "exactPrompt": via((w for w, _ in all_windows), True),
        "halfPrompt": via((w for w, flag in all_windows if flag), True),
        "beforePrompt": via(((l - 1, r - 1) for (l, r), _ in all_windows), True),
        "afterPrompt": via(((l + 1, r + 1) for (l, r), _ in all_windows), True),
    }


def fixed(histories):
    result = {str(n): {} for n in BUDGETS}
    for name, f in zip(
        base.TARGETS, (lambda m: m & -m, base.first_run, lambda m: m), strict=True
    ):
        weights = Counter()
        for m, c in histories.items():
            weights[f(m)] += c
        counts = base.coverage(weights)
        for n in BUDGETS:
            totals = sorted(counts[p] for p in PLANS[n])
            size = len(totals)
            result[str(n)][name] = {
                "best": totals[-1],
                "medianTwice": totals[size // 2] + totals[(size - 1) // 2],
            }
    return result


def measure(month, catalog, days, cache):
    groups = list(assign(month, catalog, days[15]))
    scores = {str(n): {m: [0] * len(FIELDS) for m in MODES} for n in BUDGETS}
    histories = Counter()
    frequencies = Counter(dict.fromkeys(map(str, range(6)), 0))
    available = 0
    for group in groups:
        actual = []
        for k, _ in group:
            lower, missing, _ = base.series(days[15][k], [r.get(k) for r in days[16:]])
            histories[lower] += 1
            actual.append((lower & -lower, base.first_run(lower), lower, missing))
        runs = [a[1] for a in actual]
        flags = [flag for k, flag in group]
        available += sum(flag and bool(r) for r, flag in zip(runs, flags, strict=True))
        frequencies[str(sum(map(bool, runs)))] += 1
        choices = schedules(runs, flags, cache)
        for i, table in enumerate(scores.values()):
            original = sum(bool(x & choices["none"][i]) for x in runs)
            for method, plans in choices.items():
                row = table[method]
                plan = plans[i]
                hit = 0
                for a, b, c, d in actual:
                    row[0] += bool(plan & a)
                    hit += bool(plan & b)
                    row[2] += bool(plan & c)
                    row[3] += (plan & d).bit_count()
                row[1] += hit
                row[4 if hit > original else 5 if hit == original else 6] += 1
    return {
        "groups": len(groups),
        "excluded": len(days[15]) - len(groups) * 5,
        "eligible": len(groups) * 5 - histories[0],
        "frequency": dict(frequencies),
        "available": available,
        "fixed": fixed(histories),
        "scores": {
            n: {m: dict(zip(FIELDS, r, strict=True)) for m, r in table.items()}
            for n, table in scores.items()
        },
    }


def compare_js(cache):
    code = """
const W=require('./tools/when.js'), fs=require('node:fs'),assert=require('node:assert/strict');
const slots=Array.from({length:14},(_,i)=>i+1);
for(const [rows,[scores,extra]] of JSON.parse(fs.readFileSync(0))){
 const windows=rows.map(([l,r],i)=>['P'+i,l,r]);
 for (const [i,budget] of [1,2,4].entries()) {
    const {times}=W.plan({slots,budget,windows});
    assert.equal(times.reduce((m,t)=>m | (1<<(t-1)),0),scores[i]);
    const t=W.plan({slots,budget,windows,preferStarts:true}).times;
    assert.equal(t.reduce((m,q)=>m | (1<<(q-1)),0),extra[i]);
 }
}
"""
    subprocess.run(
        ["node", "-e", code],
        input=json.dumps(list(cache.items())).encode(),
        check=True,
        cwd=Path(__file__).resolve().parents[1],
        timeout=120,
    )


def build():
    cache = {}
    months = {}
    for month in base.panel.prior.PINS:
        catalog, days, _ = base.panel.load(month)
        months[month] = measure(month, catalog, days, cache)
        del catalog, days
    compare_js(cache)
    return verify(
        {
            "months": months,
            "total": base.totals(months),
            "windows": len(cache),
            "pins": base.panel.prior.PINS,
        }
    )


def verify(data):
    require(
        data["pins"] == base.panel.prior.PINS
        and set(data["months"]) == set(base.panel.prior.PINS)
    )
    require(data["total"] == base.totals(data["months"]) and data["windows"] > 0)
    raw = base.OUT.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == base.PIN)
    source = json.loads(raw)["months"]
    for month, row in data["months"].items():
        n = row["groups"]
        count = row["eligible"]
        ref = source[month]["all"]
        require(
            n * 5 + row["excluded"] == ref["registered"] and count <= ref["eligible"]
        )
        require(0 <= row["available"] <= count and sum(row["frequency"].values()) == n)
        require(sum(int(i) * c for i, c in row["frequency"].items()) == count)
        require(set(row["scores"]) == set(map(str, BUDGETS)))
        for size, values in row["scores"].items():
            require(set(values) == set(MODES))
            fixed = row["fixed"][size]
            for method, a in values.items():
                require(set(a) == set(FIELDS))
                require(0 <= a["first"] <= a["episode"] <= a["ever"] <= count)
                require(a["missing"] <= 5 * n * int(size))
                require(a["better"] + a["worse"] + a["equal"] == n)
                require(
                    a["episode"] <= values["exact"]["episode"]
                    and a["first"] <= values["starts"]["first"]
                )
                if method in ("none", "middle", "early"):
                    require(all(a[f] <= fixed[f]["best"] for f in base.TARGETS))
            require(values["exact"]["worse"] == 0)
            require(values["exact"]["episode"] >= fixed["episode"]["best"])
            require(values["starts"]["first"] >= fixed["first"]["best"])
            require(values["exactPrompt"]["episode"] == values["exact"]["episode"])
            require(values["exactPrompt"]["first"] >= values["exact"]["first"])
    original = json.loads(json.dumps(data))
    for row in [original["total"], *original["months"].values()]:
        for table in row["scores"].values():
            for method in MODES:
                if method.endswith("Prompt"):
                    del table[method]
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
    result = verify(json.loads(raw, object_pairs_hook=unique))
    if args.replay:
        require(build() == result)
    print("When groups", digest, result["total"]["groups"], result["windows"])


if __name__ == "__main__":
    main()
