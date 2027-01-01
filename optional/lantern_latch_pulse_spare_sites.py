"""Post hoc sensitivity by public premise code. No new data or refitting."""

import argparse
import json
import random
from collections import Counter, defaultdict

from tools.sale_times import require, unique

from . import lantern_latch_pulse_spare_ab as ab

f, q = ab.f, ab.q
FILE = q.BASE / (f.STEM + "-sites.json")
PIN = "83d7cfe56007d32b913ee84d98a6c3ec4e6a1fa809fe1aac1bf4cc5eb662e87c"
DRAWS = 5000
SEED = 191
CLOCKS = {
    "spread8": ("spread", 8),
    "spread13": ("spread", 13),
    "spread11": ("spread", 11),
    "first": ("first", 8),
    "learned": ("learned", 8),
}


def sensitivity(pairs):
    """Keep months together and all catalog groups within each premise together.

    Fixed controls selected on the full dataset are not reselected inside
    each draw. These are descriptive fluctuations, not a deployment interval.
    """
    base = sum(x for x, _ in pairs)
    new = sum(y for _, y in pairs)
    require(len(pairs) > 1 and new > max(y for _, y in pairs))
    omitted = [(base - x) / (new - y) for x, y in pairs]
    # Reuse identical resampled clusters for every comparator.
    rng = random.Random(SEED)
    ratios = []
    for _ in range(DRAWS):
        xs, ys = zip(*rng.choices(pairs, k=len(pairs)), strict=True)
        denom = sum(ys)
        if denom:
            ratios.append(sum(xs) / denom)
    ratios.sort()
    require(len(ratios) == DRAWS)
    return {
        "better": sum(x > y for x, y in pairs),
        "worse": sum(x < y for x, y in pairs),
        "tied": sum(x == y for x, y in pairs),
        "leave_one_out": [min(omitted), max(omitted)],
        "resampled_p025_p975": [ratios[DRAWS // 40 - 1], ratios[39 * DRAWS // 40 - 1]],
    }


def measure():
    model = f.read()["model"]
    rows = defaultdict(Counter)
    months = []
    for month, sha, days in ab.PANELS.values():
        raw = f.field.field.d.daily(month, sha, days)
        _, paths = f.field.field.panel.cohorts(raw, 25)
        shops = set()
        for (store, _), items in paths.items():
            for j in range(0, len(items) - 9, 10):
                data = items[j : j + 10]
                caps = f.field.single.limits("all", 0, data)
                c = f.policy.Catalog(tuple(zip(*data, strict=True)), caps)
                shops.add(store)
                r = rows[store]
                r.update({"groups": 1, "episodes": len(c.ends)})
                for key, (name, n) in CLOCKS.items():
                    r[key] += c.score(c.trace(name, model, n, ()), ())["missed"]
        months.append(shops)
    doc = {
        "credit": ab.CREDIT
        | {
            "changes": "Re-aggregated simulated missed price opportunities by public premise across two months. No customer or notification records."
        },
        "source": ab.PIN,
        "seed": SEED,
        "draws": DRAWS,
        "premises": len(rows),
        "months": list(map(len, months)),
        "overlap": len(months[0] & months[1]),
        "totals": dict(sum(rows.values(), Counter())),
        "comparisons": {
            k: sensitivity([(r[k], r["learned"]) for r in rows.values()])
            for k in CLOCKS
            if k != "learned"
        },
    }
    check(doc)
    return doc


def check(doc):
    expected = ab.totals(ab.read())
    require(doc["source"] == ab.PIN and doc["seed"] == SEED and doc["draws"] == DRAWS)
    require(doc["premises"] == sum(doc["months"]) - doc["overlap"] > 0)
    total = doc["totals"]
    require(
        total["episodes"] == expected["episodes"]
        and total["groups"] == expected["groups"]
    )
    for k in CLOCKS:
        require(total[k] == expected["arms"][k]["missed"])
    require(
        ab.matched(expected)[2] == "spread13"
        and ab.matched(expected, "with64")[2] == "spread11"
    )
    require(set(doc["comparisons"]) == set(CLOCKS) - {"learned"})
    for k, r in doc["comparisons"].items():
        require(sum(r[t] for t in ("better", "worse", "tied")) == doc["premises"])
        for label in ("resampled_p025_p975", "leave_one_out"):
            lo, hi = r[label]
            require(0 <= lo <= total[k] / total["learned"] <= hi)


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    require(q.digest(raw) == PIN and raw == q.canonical(doc))
    check(doc)
    return doc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    doc = read()
    if parser.parse_args().replay:
        require(measure() == doc)
    print(doc["premises"], doc["comparisons"])
