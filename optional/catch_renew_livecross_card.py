"""Match full cart labels to two encodings of public, budget-independent evidence."""

import gzip
import json
import sys
from collections import Counter
from hashlib import sha256
from itertools import combinations

from tools import offerwatch_renew_livecross_card as card

from .catch_renew_livecross import capture, need

ROOT = capture.ROOT
OUT = ROOT / "results/measured/catch-renew-livecross-card.json"
FILES = [
    ROOT / "examples/renew-livecross" / f"store-{zone}.csv"
    for zone in ("04524", "63122")
]


def decision(values, base, limit):
    previous = values[0]
    best = None
    for i, value in enumerate(values[1:], base + 1):
        if value is None or value > limit:
            best = None
        elif previous is not None and previous > limit:
            best = i
        previous = value
    return best


def audit(columns):
    n = len(columns[0])
    caps = sorted({1} | {x for c in columns for x in c if x is not None})
    stats = Counter()
    for a, b in combinations(range(n), 2):
        prices = [c[a : b + 1] for c in columns]
        data = card.make(a + 1, prices)
        stats["windows"] += 1
        items = []
        for kind in ("html", "json"):
            raw = card.render(data, kind)
            stats[kind + "Bytes"] += len(raw)
            parsed = card.local_roundtrip(raw, kind)
            need(data == parsed)
            items.append(parsed[2])
        for i, values in enumerate(prices):
            before = values[0]
            now = values[-1]
            for cap in caps:
                stats["comparisons"] += 1
                gold = decision(values, a + 1, cap)
                stats["eligible"] += gold is not None
                need(
                    all(
                        x[i][0] == now and card.lookup(x[i], cap) == gold for x in items
                    )
                )
                endpoints = (
                    before is not None
                    and before > cap
                    and now is not None
                    and now <= cap
                )
                loose = (
                    now is not None
                    and now <= cap
                    and any(v is not None and v > cap for v in values)
                )
                if gold:
                    stats["endMiss"] += not endpoints
                    stats["endWrongRevision"] += endpoints and gold != b + 1
                    stats["looseMiss"] += not loose
                else:
                    stats["endFalse"] += endpoints
                    stats["looseFalse"] += loose
    return {"distinctCapIntervals": len(caps), **stats}


def synthetic(case):
    def price(index, revision):
        base = 200000 + index * 141
        if case == "sparse":
            return base - (revision + 63 - index) // 64
        if case == "pulse":
            return base - 10000 * (revision % 2)
        if case == "fall":
            return base - revision
        x = (revision + 129 * index) * 2654435761 % 4294967296
        if case == "missing" and x % 9 == 0:
            return None
        return base + x % 100000

    return [[price(i, r) for r in range(129)] for i in range(64)]


def cost(columns):
    n = len(columns[0])
    items = card.make(1, columns)
    rows = list(zip(*columns, strict=True))
    edits = [
        [[i, v] for i, v in enumerate(rows[t]) if v != rows[t - 1][i]]
        for t in range(1, n)
    ]
    packets = {"full": [1, n, rows], "edits": [1, n, rows[0], edits], "card": items}
    result = {}
    for k, body in packets.items():
        raw = card.pack(body)
        result[k] = [len(raw), len(gzip.compress(raw, compresslevel=6, mtime=0))]
    result["points"] = sum(len(x[1]) for x in items[-1])
    return result


def compute():
    cases = {f.stem: card.columns(f.read_bytes()) for f in FILES}
    paths = [
        *FILES,
        ROOT / "research/catch-renew-livecross-card-plan.ko.md",
        ROOT / "tools/offerwatch_renew_livecross_card.py",
        ROOT / "tools/offerwatch_renew_livecross_replay.py",
    ]
    return {
        "sources": {p.name: sha256(p.read_bytes()).hexdigest() for p in paths},
        "cases": {k: audit(c) for k, c in cases.items()},
        "sizes": {
            k: cost(c)
            for k, c in (
                cases
                | {
                    name: synthetic(name)
                    for name in ("sparse", "pulse", "fall", "vary", "missing")
                }
            ).items()
        },
    }


if __name__ == "__main__":
    data = compute()
    if sys.argv[1:] == ["--write"]:
        with OUT.open("x") as f:
            json.dump(data, f, sort_keys=True, separators=(",", ":"))
            f.write("\n")
    need(json.loads(OUT.read_bytes()) == data)
    print(data["cases"])
