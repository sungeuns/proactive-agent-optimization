"""Observed returns after registering during a discount. Public counts only."""

import hashlib
import json
import sys
from collections import Counter
from itertools import combinations
from pathlib import Path

from . import catch_ledger_sources as prior

FILE = prior.FILE.with_name("catch-renew-prices.json")
PLAN = prior.PLAN.with_name("catch-renew-prices-plan.ko.md")
MARKETS = prior.store_prices.MARKETS
MAIN = prior.PAIRS
NEAR = tuple(
    (a, b)
    for offset in (0, 9, 18)
    for a, b in combinations(range(offset, offset + 9), 2)
    if a + 1 < b
)
need = prior.need


def encode(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":")).encode()


def sources():
    return [
        prior.digest(Path(f))
        for f in (
            prior.store_prices.MANIFEST,
            prior.ledger_history.__file__,
            prior.clock.__file__,
            prior.__file__,
            PLAN,
        )
    ]


def collapse(quotes):
    ranks = {
        price: i for i, price in enumerate(sorted({q for row in quotes for q in row}))
    }
    return tuple((ranks[x], ranks[y]) for x, y in quotes)


def extract(reducer=None):
    if reducer is None:
        reducer = study
    counts = [Counter() for _ in MARKETS]
    for i, f in enumerate(prior.clock.manifest()):
        rows = prior.ledger_history.prices(f)
        if not i:
            panel = {k: [v] for k, v in rows.items()}
        else:
            panel = {k: v for k, v in panel.items() if k in rows}
            for key, values in panel.items():
                values.append(rows[key])
    for key, values in panel.items():
        counts[key % len(MARKETS)][collapse(values)] += 1
    return {k: reducer(c) for k, c in zip(MARKETS, counts, strict=True)}


def pair(counts, a, b):
    need(0 <= a < a + 1 < b <= 26)
    keys = [
        "enrolled",
        "active",
        "truth",
        "equal",
        "cheaper",
        "cheaper_hit",
        "changed",
        "changed_hit",
        "latest",
        "latest_equal",
    ]
    summary = dict.fromkeys(keys, 0)
    hits = [0] * (b - a - 1)
    same = [0] * (b - a - 1)
    for path, count in counts.items():
        before, regular = path[a]
        if before >= regular:
            continue
        summary["enrolled"] += count
        final, advertised = path[b]
        if final >= advertised:
            continue
        summary["active"] += count
        equal = final == before
        if final < before:
            summary["cheaper"] += count
        if not equal:
            summary["changed"] += count
        last = None
        for i, (price, normal) in enumerate(path[a + 1 : b]):
            if price == normal:
                last = price
                if price > final:
                    hits[i] += count
                    if equal:
                        same[i] += count
        if last is None:
            continue
        summary["truth"] += count
        if equal:
            summary["equal"] += count
        else:
            summary["changed_hit"] += count
            if final < before:
                summary["cheaper_hit"] += count
        if last > final:
            summary["latest"] += count
            if equal:
                summary["latest_equal"] += count
    return {**summary, "hits": hits, "same": same}


def study(counts):
    return {
        "paths": sum(counts.values()),
        "pairs": [pair(counts, a, b) for a, b in MAIN + NEAR],
    }


def validate(doc):
    need(doc["sources"] == sources())
    need(sorted(doc["regions"]) == sorted(MARKETS))
    for region in doc["regions"].values():
        for row, (a, b) in zip(region["pairs"], MAIN + NEAR, strict=True):
            need(len(row["hits"]) == len(row["same"]) == b - a - 1)
            need(
                all(
                    type(x) is int and x >= 0
                    for v in row.values()
                    for x in (v if isinstance(v, list) else [v])
                )
            )
            need(
                row["latest_equal"]
                <= row["equal"]
                <= row["truth"]
                <= row["active"]
                <= row["enrolled"]
                <= region["paths"]
            )
            need(
                row["cheaper_hit"] <= row["cheaper"] <= row["changed"] <= row["active"]
            )
            need(row["cheaper_hit"] <= row["changed_hit"] <= row["changed"])
            need(row["truth"] == row["changed_hit"] + row["equal"])
            need(row["latest_equal"] <= row["latest"] <= row["truth"])
            for same, h in zip(row["same"], row["hits"], strict=True):
                need(same <= row["equal"] and same <= h <= row["truth"])


def total(doc, markets=MARKETS, indices=range(3)):
    result = Counter()
    for i in indices:
        rows = [doc["regions"][k]["pairs"][i] for k in markets]
        for row in rows:
            result.update({k: n for k, n in row.items() if type(n) is int})
        hits = [sum(x) for x in zip(*(r["hits"] for r in rows), strict=True)]
        same = [sum(x) for x in zip(*(r["same"] for r in rows), strict=True)]
        m = (len(hits) - 1) // 2
        result.update(
            first=hits[0],
            mid=hits[m],
            last=hits[-1],
            best=max(hits),
            mid_equal=same[m],
            last_equal=same[-1],
        )
    return dict(result)


def verify(doc):
    validate(doc)
    need(hashlib.sha256(encode(doc)).hexdigest() == PIN)
    return {
        "main": total(doc),
        "within": total(doc, indices=range(len(MAIN), len(MAIN + NEAR))),
    }


PIN = "60f192aaa50ca19ae8b27a5422a21d23121567803a4deefae31077d648c49704"

if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--replay"]))
    saved = json.loads(FILE.read_bytes())
    if sys.argv[1:]:
        need(encode(extract()) == encode(saved["regions"]))
    print(verify(saved))
