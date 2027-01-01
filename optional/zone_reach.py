"""Count distinct products per Olist seller and buyer-seller pair. Research only."""

import argparse
import json
from collections import defaultdict
from zipfile import ZipFile

from tools.sale_times import require, unique

from . import zone_history as h

OUT = h.ROOT / "results/zone-reach.json"
PIN = "0bac33e326802a69bfef9cb5880eca9f59f4db65e64be51ec17554ae6cee2168"
CUTS = (5, 19, 25, 100)
CREDIT = {
    **h.CREDIT,
    "changes": "Joined three tables and counted distinct purchased products per seller and buyer-seller pair across delivered single-line orders.",
}


def spread(groups):
    sizes = [len(values) for values in groups.values()]
    return {
        "groups": len(sizes),
        "distinctSum": sum(sizes),
        "max": max(sizes, default=0),
        "atLeast": {str(k): sum(n >= k for n in sizes) for k in CUTS},
    }


def summarize(rows):
    pairs, sellers = defaultdict(set), defaultdict(set)
    for row in rows:
        pairs[row.buyer, row.seller].add(row.product)
        sellers[row.seller].add(row.product)
    return {"pairs": spread(pairs), "sellers": spread(sellers)}


def calculate():
    history = h.verified()
    require(h.digest(h.SOURCE) == h.ZIP_SHA)
    with ZipFile(h.SOURCE) as archive:
        rows, counts = h.purchase_rows(*(h.read(archive, k) for k in h.HEADERS))
    require(counts == history["counts"])
    return {
        "credit": CREDIT,
        "sourceSha256": h.ZIP_SHA,
        "purchaseDates": history["purchaseDates"],
        "orders": len(rows),
        **summarize(rows),
    }


def verified():
    history = h.verified()
    require(h.digest(OUT) == PIN)
    doc = json.loads(OUT.read_bytes(), object_pairs_hook=unique)
    require(doc["credit"] == CREDIT and doc["sourceSha256"] == h.ZIP_SHA)
    require(doc["purchaseDates"] == history["purchaseDates"])
    require(doc["orders"] == history["counts"]["outcomes"]["used"])
    pairs, sellers = doc["pairs"], doc["sellers"]
    for key in ("groups", "distinctSum"):
        require(0 < sellers[key] <= pairs[key] <= doc["orders"])
    require(0 < pairs["max"] <= sellers["max"] <= doc["orders"])
    for row in (sellers, pairs):
        previous = row["groups"]
        lower = previous
        last = 1
        for k in CUTS:
            n = row["atLeast"][str(k)]
            require(0 <= n <= previous and (n > 0) == (row["max"] >= k))
            lower += (k - last) * n
            last, previous = k, n
        require(lower <= row["distinctSum"] <= row["groups"] * row["max"])
    return doc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--crosscheck", action="store_true")
    args = parser.parse_args()
    doc = verified()
    if args.crosscheck:
        require(doc == calculate())
    print(
        "Olist aggregate counts verified:",
        doc["pairs"]["groups"],
        "buyer-seller pairs.",
    )


if __name__ == "__main__":
    main()
