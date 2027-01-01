"""Counterfactual one-row fee faults in two checked Sieve shop histories."""

import json
from collections import Counter
from math import comb

from tools.sale_times import require, unique

from . import sieve

PLAN = sieve.PLAN.with_name("sieve-fault-plan.ko.md")
PLAN_PIN = "56f4a2b491666555faf81e8fe55cd7463b29a83ff6d2db5597ff5ffacb95328b"
OUT = sieve.OUT.parent.parent / "sieve-fault.json"
MODES = ("full", "none", "sku", "shared")


def outcome(path, cap):
    posts = {}
    eligible = []
    for t, x in enumerate(path):
        if x <= cap and sum(p <= x for p in path[:t]) < 2:
            posts[t] = x
        if x <= 10000:
            eligible.append(t)
    return posts, *(eligible + [None, None])[:2]


def probe(path, cap, t, alternatives):
    base, first, second = outcome(path, cap)
    effects = set()
    for price in set(alternatives) - {path[t]}:
        variant = path[:t] + [price] + path[t + 1 :]
        posts, a, b = outcome(variant, cap)
        if posts != base:
            effects.add("public")
            if posts.keys() != base.keys():
                effects.add("schedule")
            if base.keys() - posts.keys():
                effects.add("spurious")
            if posts.keys() - base.keys():
                effects.add("missing")
            if any(posts[k] != base[k] for k in base.keys() & posts.keys()):
                effects.add("amount")
        if first != a:
            effects.add("first")
        if second != b:
            effects.add("second")
        if first != a or second != b:
            effects.add("either")
    return effects


def sampling(n, draws):
    require(0 <= draws <= n)
    # Any fixed set of m distinct faulty rows, sampled without replacement.
    return {
        "pool": n,
        "draws": draws,
        "miss_per_trillion": {
            str(m): round(10**12 * comb(n - draws, m) / comb(n, m))
            for m in (1, 5, 10, 100)
            if m <= n
        },
    }


def analyze(shops):
    size = sum(len(c["items"]) for shop in shops for c in shop["cases"])
    budget = size // 10
    counts = {mode: Counter() for mode in MODES}
    changes = 0
    for shop in shops:
        cases = shop["cases"]
        for i, k in enumerate(sieve.KEYS):
            path = [c["seller"]["full"][2][k][2] for c in cases]
            cap = 10000 + i
            posts = outcome(path, cap)[0]
            require(
                posts
                == {
                    t: dict(c["issued"])[k]
                    for t, c in enumerate(cases)
                    if k in dict(c["issued"])
                }
            )
            for t, c in enumerate(cases):
                sku, unit, low, high, _ = c["items"][i]
                require(sku == k)
                endpoints = {unit + low, unit + high} - {path[t]}
                changes += len(endpoints)
                effects = probe(path, cap, t, endpoints)
                changed = t == 0 or unit != cases[t - 1]["items"][i][1]
                paid = {m for m, r in c["seller"].items() if k in r[2]}
                require("full" in paid and (not effects or "none" in paid))
                require("either" not in effects or "public" in effects)
                for m, counter in counts.items():
                    if m in paid:
                        counter["paid"] += 1
                        continue
                    counter["skipped"] += 1
                    counter.update(effects)
                    if "none" in paid:
                        counter["target"] += 1
                    if changed:
                        counter["changed"] += 1
                    else:
                        counter.update("steady_" + flag for flag in effects)
    result = {}
    keys = (
        "paid",
        "skipped",
        "public",
        "schedule",
        "spurious",
        "missing",
        "amount",
        "first",
        "second",
        "either",
        "changed",
        "steady_public",
        "steady_either",
        "target",
    )
    for mode, counter in counts.items():
        stats = {key: counter[key] for key in keys}
        require(stats["paid"] + stats["skipped"] == size)
        if stats["paid"] <= budget:
            remaining = budget - stats["paid"]
            for pool in ("skipped", "target"):
                n = stats[pool]
                stats[pool + "_sample"] = sampling(n, min(n, remaining))
            for key in ("public", "either"):
                stats[key + "_uncovered_min"] = max(0, stats[key] - remaining)
        result[mode] = stats
    return {"rows": size, "mutations": changes, "budget": budget, "modes": result}


def report():
    require(sieve.digest(PLAN) == PLAN_PIN)
    return {"plan": PLAN_PIN, "source": sieve.PIN, **analyze(sieve.load()["shops"])}


def load():
    saved = json.loads(OUT.read_text(), object_pairs_hook=unique)
    require(saved == report())
    return saved


if __name__ == "__main__":
    data = load()
    print("Checked", data["mutations"], "single-row counterfactuals.")
