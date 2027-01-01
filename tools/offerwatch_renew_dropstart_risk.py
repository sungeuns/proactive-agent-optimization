"""Local, paired replay of early notice versus waiting for a fresh basket."""

import csv
import io
import json
import sys
from collections import Counter
from math import comb

FIELDS = ("fixed", "changed", "wait", "early")
RESULTS = ("valid", "wrong", "missed", "quiet")
COSTS = (0, 1, 2, 5, 10)


def parse(raw):
    if len(raw) > 32768:
        raise ValueError("input too large")
    rows = list(
        csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
    )
    if not 2 <= len(rows) <= 81 or tuple(rows[0]) != FIELDS:
        raise ValueError("paired samples only")
    output = []
    for f, c, a, b in rows[1:]:
        if (
            f not in ("0", "1")
            or c not in ("0", "1")
            or a not in RESULTS
            or b not in RESULTS
        ):
            raise ValueError("invalid paired outcome")
        if "quiet" in (a, b) and ({"valid", "missed"} & {a, b}):
            raise ValueError("inconsistent eligibility")
        output.append((int(f), int(c), a, b))
    return output


def vector(outcome):
    return int(outcome == "valid"), int(outcome == "wrong")


def count(rows):
    return tuple(map(sum, zip(*(vector(r) for r in rows), strict=True)))


def shifts(pairs):
    # Exchangeable rows with the same effect are folded before counting subsets.
    diffs = Counter()
    for old, new in pairs:
        a, b = vector(old)
        x, y = vector(new)
        diffs[x - a, y - b] += 1
    paths = Counter({(0, 0, 0): 1})
    for (x, y), n in diffs.items():
        expanded = Counter()
        for k in range(n + 1):
            ways = comb(n, k)
            for (size, good, bad), v in paths.items():
                expanded[size + k, good + x * k, bad + y * k] += ways * v
        paths = expanded
    return paths


def model(rows, add):
    base = count(a for _, _, a, _ in rows)
    good, bad = count(b if f else a for f, _, a, b in rows)
    if add:
        pairs = [(a, b) for f, c, a, b in rows if c and not f]
    else:
        pairs = [(b, a) for f, c, a, b in rows if f and not c]
    ways = shifts(pairs)
    result = [Counter() for _ in range(len(pairs) + 1)]
    for (k, y, z), n in ways.items():
        result[k][good + y, bad + z] += n
    table = []
    for k, pop in enumerate(result):
        total = sum(pop.values())
        if total != comb(len(pairs), k):
            raise ValueError("combination count")
        change = {}
        for cost in COSTS:
            d = [((g - base[0]) - cost * (b - base[1]), n) for (g, b), n in pop.items()]
            change[cost] = {
                "min": min(x for x, _ in d),
                "max": max(x for x, _ in d),
                "sum": sum(x * n for x, n in d),
                "nonpositive": sum(n for x, n in d if x <= 0),
            }
        table.append(
            {
                "k": k,
                "ways": total,
                "valid": [min(g for g, _ in pop), max(g for g, _ in pop)],
                "wrong": [min(b for _, b in pop), max(b for _, b in pop)],
                "change": change,
            }
        )
    return table


def report(rows):
    return {
        "wait": count(a for _, _, a, _ in rows),
        "tagged": count(b if f else a for f, _, a, b in rows),
        "all": count(b for _, _, _, b in rows),
        "falseTags": model(rows, True),
        "lostTags": model(rows, False),
    }


def summary(result):
    out = {k: result[k] for k in ("wait", "tagged", "all")}
    for key in ("falseTags", "lostTags"):
        rows = result[key]
        out[key] = {
            "candidates": len(rows) - 1,
            "costs": {
                cost: {
                    metric: next(
                        (r["k"] for r in rows if r["change"][cost][metric] <= 0), None
                    )
                    for metric in ("min", "sum", "max")
                }
                for cost in COSTS
            },
        }
    return out


if __name__ == "__main__":
    try:
        if sys.argv[1:] not in ([], ["--all"]):
            raise ValueError
        scores = report(parse(sys.stdin.buffer.read(32769)))
        print(json.dumps(scores if sys.argv[1:] else summary(scores)))
    except (ValueError, UnicodeError, csv.Error):
        raise SystemExit(
            "expected fixed,changed,wait,early with 1 to 80 paired rows"
        ) from None
