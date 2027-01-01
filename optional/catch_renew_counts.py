"""Post-hoc sensitivity to repeated registrations and one versus two shared observations."""

import hashlib
import json
import sys
from collections import Counter
from itertools import combinations

from . import catch_renew_prices as prices

FILE = prices.FILE.with_name("catch-renew-counts.json")
MAIN, need, encode = prices.MAIN, prices.need, prices.encode
PIN = "0c3b354b53be8398a1f6fde8a26c5cc00c0786f1d98372a7cd4b6a08719717ac"


def collect(panel):
    masks = [Counter() for _ in MAIN]
    total = Counter()
    for path, count in panel.items():
        ends = set()
        for i, (a, b) in enumerate(MAIN):
            if any(path[k][0] >= path[k][1] for k in (a, b)):
                continue
            bits = sum(
                1 << j
                for j, (q, v) in enumerate(path[a + 1 : b])
                if q == v and q > path[b][0]
            )
            if bits:
                masks[i][bits] += count
                ends.add(b)
        if ends:
            total.update(by_item_market=count, by_item_market_end=count * len(ends))
    return {
        **total,
        "groups": [sorted([m, n] for m, n in row.items()) for row in masks],
    }


def options(table, a, b):
    def cover(points):
        chosen = sum(1 << (i - a - 1) for i in set(points))
        return sum(v for k, v in table.items() if k & chosen)

    end = 9 if a == 4 else 18
    result = {
        "all": sum(table.values()),
        "after": cover([end]),
        "two": cover([end, b - 1]),
    }
    for n in (1, 2, 3):
        maximum = max(cover(p) for p in combinations(range(a + 1, b), n))
        result[f"best{n}"] = maximum
    return result


def report(doc):
    need(sorted(doc) == sorted(prices.MARKETS))
    original = json.loads(prices.FILE.read_bytes())
    prices.verify(original)
    out = []
    for i, (a, b) in enumerate(MAIN):
        all_masks = Counter()
        for k, v in doc.items():
            masks = dict(v["groups"][i])
            need(len(masks) == len(v["groups"][i]))
            need(
                all(
                    type(j) is int
                    and type(n) is int
                    and 1 <= j < 1 << (b - a - 1)
                    and n >= 1
                    for j, n in masks.items()
                )
            )
            check = original["regions"][k]["pairs"][i]
            need(sum(masks.values()) == check["truth"])
            need(
                [
                    sum(n for j, n in masks.items() if j & (1 << t))
                    for t in range(b - a - 1)
                ]
                == check["hits"]
            )
            all_masks.update(masks)
        out.append(options(all_masks, a, b))
    return {
        "pairs": out,
        "unique": sum(v["by_item_market"] for v in doc.values()),
        "ends": sum(v["by_item_market_end"] for v in doc.values()),
        "total": {key: sum(row[key] for row in out) for key in out[0]},
    }


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--replay"]))
    d = json.loads(FILE.read_bytes())
    need(hashlib.sha256(encode(d)).hexdigest() == PIN)
    if sys.argv[1:]:
        need(encode(prices.extract(collect)) == encode(d))
    print(report(d))
