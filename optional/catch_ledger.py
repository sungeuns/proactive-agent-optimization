"""Independent comparison of checkout opportunities. Recompute exact ties for each list."""

import json
import sys
from collections import Counter
from fractions import Fraction
from pathlib import Path

from . import catch_ledger_words as extra

h = extra.h
ROOT = h.ROOT
need = h.need
OUT = ROOT / "results/measured/catch-ledger.json"
JS = ROOT / "tools/catch-ledger.js"
RULES = ("price", "terms", "words", "code", "blend", "full")
LABELS = ("id", "joint", "drop", "disputed", "unknown")
BUDGETS = (1, 5, 25)


def priority(k, rule):
    words, code, start, end, rise, cut = [bool(k & (1 << b)) for b in range(5, -1, -1)]
    if rule == "price":
        return cut, rise
    if rule == "code":
        return (code,)
    first = 0 if cut else (1 if start else 2 if end or rise else 3)
    if cut or rule in ("blend", "full") and code:
        return (cut, True)
    return (False, False, -first, first == 3 and rule in ("words", "full") and words)


def selected(shape, rule, budget):
    ordered = sorted(((priority(k, rule), k, n) for k, n in shape), reverse=True)
    remaining = budget
    rates = {}
    while ordered:
        key = ordered[0][0]
        tied = [(k, n) for q, k, n in ordered if q == key]
        size = sum(n for _, n in tied)
        frequency = Fraction(min(size, remaining), size)
        for k, _ in tied:
            rates[k] = frequency
        remaining = max(remaining - size, 0)
        ordered = ordered[len(tied) :]
    need(sum(rates[k] * n for k, n in shape) == min(budget, sum(n for k, n in shape)))
    return rates


def population(cells, budget):
    # Merge only products with the same public observations and identical selection chances.
    events = Counter()
    for hist in cells:
        for n, shape in hist:
            policies = [selected(shape, rule, budget) for rule in RULES]
            for k, amount in shape:
                events[k, tuple(row[k] for row in policies)] += n * amount
    return events


def relevant(k, label):
    x, y = bool(k & 16), bool(k & 8)
    return {
        "id": x,
        "joint": x and y,
        "drop": bool(k & 1),
        "unknown": None,
        "disputed": x if x == y else None,
    }[label]


def burden(widths):
    whole = sum(w * n for w, n in widths.items())

    def required(goal):
        done = 0
        for w, count in sorted(widths.items(), reverse=True):
            if count * w >= goal:
                return done + int(-(-goal // w))
            done += count
            goal -= count * w
        return done

    return [required(whole / 2), required(whole * 9 / 10), sum(widths.values())]


def calculate(events, label):
    scores = {k: 0 for k in RULES}
    unscored = known = 0
    missing = Counter()
    for (k, prob), amount in events.items():
        right = relevant(k, label)
        if right is None:
            unscored += amount
            missing[prob] += amount
        elif right:
            known += amount
            for name, chance in zip(RULES, prob, strict=True):
                scores[name] += float(chance) * amount
    summary = {
        "yes": known,
        "unknown": unscored,
        "scores": {k: round(v, 7) for k, v in scores.items()},
    }
    for base, test in (("terms", "blend"), ("words", "full")):
        center = scores[test] - scores[base]
        diff = Counter()
        for prob, n in missing.items():
            d = prob[RULES.index(test)] - prob[RULES.index(base)]
            if d:
                diff[d] += n
        widths = Counter()
        for d, n in diff.items():
            widths[abs(d)] += n
        low = center + sum(float(w) * n for w, n in diff.items() if w < 0)
        high = center + sum(float(w) * n for w, n in diff.items() if w > 0)
        summary[base] = {
            "range": [round(low, 7), round(high, 7)],
            "review": burden(widths),
        }
    return summary


def sources():
    return {
        str(f.relative_to(ROOT)): h.DIGEST(f)
        for f in (Path(__file__), JS, extra.OUT, h.OUT)
    }


def envelope(events, target):
    """Fractional relaxation with all relevance bits unknown. Maximize baseline mass."""
    ratios = Counter()
    balance = mass = Fraction()
    for (_, prob), n in events.items():
        p, q = prob[2], prob[5]
        if p:
            ratios[q / p] += n * p
        else:
            balance += n * q
    cap = None if balance else float(max(ratios))
    for ratio, weight in sorted(ratios.items(), reverse=True):
        if balance + (ratio - target) * weight < 0:
            mass += balance / (target - ratio)
            break
        balance += (ratio - target) * weight
        mass += weight
    return {"maxRatio": cap, "baseLimit": round(float(mass), 9)}


def measure():
    data = extra.verify(json.loads(extra.OUT.read_bytes()))
    out = {}
    for b in BUDGETS:
        merged = {k: population([v], b) for k, v in data["cells"].items()}
        for group in ("all", "base", "repeat", "day", "gap"):
            combined = Counter()
            for k, pop in merged.items():
                if group == "all" or group in k.split("_"):
                    combined.update(pop)
            row = out.setdefault(group, {})
            row[str(b)] = {
                "items": combined.total(),
                "checks": sum(
                    p[0] * count for (_, p), count in combined.items()
                ).numerator,
            }
            row[str(b)]["ceilings"] = {str(m): envelope(combined, m) for m in (10, 100)}
            for target in LABELS:
                row[str(b)][target] = calculate(combined, target)
    return {"sources": sources(), "results": out}


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--measure"]))
    data = measure()
    if sys.argv[1:]:
        with OUT.open("x") as file:
            print(json.dumps(data, sort_keys=True, separators=(",", ":")), file=file)
    need(json.loads(OUT.read_bytes()) == data)
    for budget, row in data["results"]["all"].items():
        print(
            budget,
            row["items"],
            row["checks"],
            row["id"]["scores"],
            row["unknown"]["words"],
        )
