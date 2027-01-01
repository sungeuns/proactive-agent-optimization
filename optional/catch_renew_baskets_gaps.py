"""Conservative paired identification with unobserved prices after the last witness."""

import argparse
import json
from collections import Counter

from . import catch_renew_baskets as b

check = b.check
OUT = b.OUT.with_name("catch-renew-baskets-gaps.json")
PLAN = b.PLAN.with_name("catch-renew-baskets-gaps-plan.ko.md")
PIN = "db3276d7f67037edf5900d35427d1c9d6e2ea921ace9eb0ee43e5d71e57a80e5"
RESULT = "bca9403a1932ae4703aef2dd1661f48c7bfc54b445a0e32b3c3b8488bb1895b8"


def bounds(path):
    check(path[0] > 0)
    price = path[-1]
    if price <= 0:
        return (0, 0)
    for x in reversed(path[1:-1]):
        if not x:
            return (0, 1)
        if x < 0:
            yes = int(-x > price)
            return (yes, yes)
    return (0, 0)


def difference(items, left, right):
    if left == right:
        return (0, 0)
    a, c = (items[i] if i is not None else (0, 0) for i in (left, right))
    return a[0] - c[1], a[1] - c[0]


def score(panels, gap):
    d = Counter()
    for t, start in enumerate(panels[:-gap]):
        groups, _ = b.groups(t, start)
        for keys in groups:
            paths = [
                [p.get(k, (0, None))[0] for p in panels[t : t + gap + 1]] for k in keys
            ]
            table = list(map(b.vector, paths))
            picks = b.decisions(table)
            truth = list(map(bounds, paths))
            a = picks[-1]
            certain = min(
                ((v[1], i) for i, v in enumerate(table) if truth[i][0]),
                default=(0, None),
            )[1]
            d["groups"] += 1
            d["proof"] += int(a is not None)
            d["confirmed"] += int(certain is not None)
            d["replacement"] += int(certain is not None and certain != a)
            d["unsure"] += int(a is not None and truth[a][0] == 0)
            for mode, q in zip(b.ARMS, picks, strict=True):
                lower, upper = difference(truth, a, q)
                d[mode + "_low"] += lower
                d[mode + "_high"] += upper
                d[mode + "_tie"] += int(q == a)
    return dict(d)


def sources():
    check(b.m.sha(PLAN.read_bytes()) == PIN)
    return [
        PIN,
        b.RESULT,
        b.m.sha(b.m.e.ROOT.joinpath("optional/catch_renew_baskets.py").read_bytes()),
    ]


def replay():
    src = b.m.inputs()
    result = {}
    for name in ("coles22", "wool22"):
        base, records, store = src[name]
        panels = [b.m.panel(base, r, store, name == "coles22")[0] for r in records]
        result[name] = {str(g): score(panels, g) for g in b.m.GAPS}
    return {"sources": sources(), "stores": result}


def audit(doc):
    prior = b.read()["stores"]
    check(doc["sources"] == sources() and set(doc["stores"]) == set(prior))
    for name, groups in prior.items():
        check(set(groups) == set(doc["stores"][name]))
        for gap, stats in groups.items():
            row = doc["stores"][name][gap]
            t = stats["total"]
            check(row["groups"] == t["groups"] and row["proof"] == t["proof_hit"])
            check(0 <= row["replacement"] <= row["unsure"] <= row["proof"])
            check(row["confirmed"] == row["proof"] - row["unsure"] + row["replacement"])
            for key in b.ARMS:
                same = row[key + "_tie"]
                lo = row[key + "_low"]
                hi = row[key + "_high"]
                check(0 <= same <= row["groups"])
                other = row["groups"] - same
                check(-other <= lo <= t["proof_hit"] - t[key + "_hit"] <= hi <= other)
            check(row["proof_tie"] == row["groups"])
    return doc


def read():
    raw = OUT.read_bytes()
    check(b.m.sha(raw) == RESULT)
    return audit(json.loads(raw))


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--replay", action="store_true")
    if cli.parse_args().replay:
        check(b.m.encode(audit(replay())) == OUT.read_bytes())
    for shop, groups in read()["stores"].items():
        for gap, d in groups.items():
            print(
                shop,
                gap,
                d["proof"],
                d["confirmed"],
                d["replacement"],
                [(d[a + "_low"], d[a + "_high"]) for a in b.ARMS[:-1]],
            )
