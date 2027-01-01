"""Compare outlet and whole-list re-entry on fixed, district-level PriceCatcher panels."""

import argparse
import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

from . import catch_renew_bank as bank

OUT = bank.ROOT / "results/measured/catch-renew-rival-history.json"
PIN = "351c32855afffb5ad519884e80b00429863f2d4a31192056df3af017dbe19b00"
LOOKUPS = {
    "lookup_item": "d6aec637e83edad3c839a370e6868540d55c260a9c33606445563aa2bde40d33",
    "lookup_premise": "af6c2ff195c6a70a0991523e21d9f2647233caa08511c8eabeafcc84ad4f5fda",
}
CREDIT = {
    "title": "PriceCatcher, Malaysia KPDN and DOSM, 2024-07 through 2026-09",
    "source": "https://data.gov.my/data-catalogue/pricecatcher",
    "lookup": ["https://data.gov.my/data-catalogue/" + name for name in LOOKUPS],
    "license": "https://creativecommons.org/licenses/by/4.0/",
    "changes": "Matched five outlets by item and district, converted prices to sen, constructed synthetic caps, aggregated transitions by quarter.",
}
PERIODS = [f"{y}Q{q}" for y, q in bank.QUARTERS]
SCENES = {
    "daily2": (2, 1, 2),
    "daily3": (3, 1, 2),
    "daily5": (5, 1, 2),
    "low5": (5, 1, 0),
    "weekly5": (5, 7, 2),
}
FIELDS = [
    "lists",
    "pairs",
    "unarmed",
    "armed",
    "full",
    "partial",
    "entered",
    "sellers",
    "firstOnly",
    "storeRepeat",
    "storeRepeatDays",
    "repeatOnReturn",
    "group",
    "hold",
    "handoff",
    "better",
    "betterHold",
    "betterHandoff",
    "certainPartial",
    "possiblePartial",
    "naivePartial",
    "missingBoth",
    "fullLists",
    "returnLists",
]


def need(v):
    if not v:
        raise ValueError("Inconsistent multi-outlet trial")


def lookups(cache):
    items, locations = {}, {}
    for name, pin in LOOKUPS.items():
        path = cache / (name + ".csv")
        need(bank.digest(path) == pin)
        with path.open(encoding="utf-8-sig") as stream:
            for row in csv.DictReader(stream):
                if name == "lookup_item":
                    code = int(row["item_code"])
                    if code > 0 and row["unit"].strip() and row["item"].strip():
                        items[code] = (
                            "fresh"
                            if row["item_group"] == "BARANGAN SEGAR"
                            else "other"
                        )
                else:
                    state, district = row["state"].strip(), row["district"].strip()
                    if state and district:
                        locations[int(row["premise_code"])] = (state, district)
    return items, locations


def enrollment(shops):
    """Use only the first seven days. Prefer the most widely observed day."""
    day = max(range(7), key=lambda d: sum(prices[d] > 0 for _, prices in shops))
    start = [(site, p) for site, p in shops if p[day] > 0]
    if len(start) < 5:
        return None
    start.sort(key=lambda x: (-sum(a > 0 for a in x[1][:7]), x[0]))
    chosen = [p for _, p in start[:5]]
    return day, chosen, sorted(p[day] for p in chosen)


def score(panel, day, cap, step=1):
    """A repeat needs at least one observed affordable price since enrollment."""
    n = len(panel)
    need(step in (1, 7) and 0 <= day < 7 and n and cap >= 0)
    need(len({len(p) for p in panel}) == 1 and len(panel[0]) >= 7)
    size = (1 << n) - 1
    prior = prior_seen = ever = 0
    c = Counter(lists=1)
    for d in range(day, len(panel[0]), step):
        now = seen = 0
        for i, series in enumerate(panel):
            if (price := series[d]) > 0:
                seen |= 1 << i
                if price <= cap:
                    now |= 1 << i
        if d >= 7:
            c["pairs"] += 1
            if not ever:
                c["unarmed"] += 1
            elif seen == size and prior_seen == size:
                c["full"] += 1
                new = now & ~prior
                if new:
                    c["entered"] += 1
                    c["sellers"] += new.bit_count()
                    renewed = new & ever
                    if renewed:
                        c["storeRepeatDays"] += 1
                        c["storeRepeat"] += renewed.bit_count()
                    else:
                        c["firstOnly"] += 1
                    if not prior:
                        c["group"] += 1
                        c["repeatOnReturn"] += bool(renewed)
                    else:
                        c["hold" if prior & now else "handoff"] += 1
                        best = min(p[d] for i, p in enumerate(panel) if new & (1 << i))
                        old = min(p[d - step] for p in panel)
                        # Only strictly better than yesterday AND today's incumbents.
                        if best < old and not any(
                            prior & (1 << i) and p[d] <= best
                            for i, p in enumerate(panel)
                        ):
                            c["better"] += 1
                            c["betterHold" if prior & now else "betterHandoff"] += 1
            else:
                c["partial"] += 1
                c["missingBoth"] += not (seen or prior_seen)
                if not prior:
                    c["possiblePartial"] += bool(now or seen != size)
                    c["naivePartial"] += bool(now)
                    c["certainPartial"] += bool(now and prior_seen == size)
        prior, prior_seen = now, seen
        ever |= now
    c["armed"] = c["full"] + c["partial"]
    c["fullLists"] = int(c["full"] > 0)
    c["returnLists"] = int(c["group"] > 0)
    return c


def collect(panel, items, locations):
    clusters = defaultdict(list)
    eligible = 0
    for (site, item), p in panel.items():
        if site in locations and item in items:
            eligible += 1
            if any(v > 0 for v in p[:7]):
                clusters[locations[site], item].append((site, p))
    totals = {
        key: {label: Counter(dict.fromkeys(FIELDS, 0)) for label in ("fresh", "other")}
        for key in SCENES
    }
    for (_, item), shops in clusters.items():
        if len(shops) < 5 or not (pick := enrollment(shops)):
            continue
        day, prices, opening = pick
        for key, (width, step, index) in SCENES.items():
            cap = opening[index] * 95 // 100
            totals[key][items[item]].update(score(prices[:width], day, cap, step))
    return {"mapped": eligible, "clusters": len(clusters), "cells": totals}


def reference():
    need(bank.digest(bank.OUT) == bank.PIN)
    return json.loads(bank.OUT.read_bytes())["data"]


def quarter(cache, period):
    base = reference()[period]
    panel, _, meta, daily = bank.read(cache, int(period[:4]), int(period[-1]))
    need(meta == base["meta"] and daily == base["daily"] and meta["excluded"] == 0)
    result = collect(panel, *lookups(cache))
    return {**result, "rows": sum(daily), "pairs": meta["pairs"]}


def replay(cache):
    data = {period: quarter(cache, period) for period in PERIODS}
    return {"source": bank.PIN, "lookups": LOOKUPS, "credit": CREDIT, "data": data}


def verify(c, width):
    need(set(c) == set(FIELDS) and all(type(v) is int and v >= 0 for v in c.values()))
    need(c["pairs"] == c["armed"] + c["unarmed"])
    need(c["armed"] == c["full"] + c["partial"])
    need(c["entered"] == c["hold"] + c["handoff"] + c["group"] <= c["full"])
    need(c["entered"] == c["storeRepeatDays"] + c["firstOnly"])
    need(c["entered"] <= c["sellers"] <= width * c["entered"])
    need(c["storeRepeatDays"] <= c["storeRepeat"] <= c["sellers"])
    need(c["repeatOnReturn"] <= min(c["group"], c["storeRepeatDays"]))
    need(c["group"] - c["repeatOnReturn"] <= c["firstOnly"])
    need(c["better"] == c["betterHold"] + c["betterHandoff"])
    need(c["betterHold"] <= c["hold"] and c["betterHandoff"] <= c["handoff"])
    need(
        c["certainPartial"] <= c["naivePartial"] <= c["possiblePartial"] <= c["partial"]
    )
    need(c["missingBoth"] <= c["possiblePartial"] - c["naivePartial"])
    need(
        c["returnLists"] <= min(c["fullLists"], c["group"])
        and c["fullLists"] <= c["lists"]
    )


def audit(doc):
    need(
        doc.keys() == {"source", "lookups", "credit", "data"}
        and doc["source"] == bank.PIN
    )
    need(
        doc["lookups"] == LOOKUPS
        and doc["credit"] == CREDIT
        and set(doc["data"]) == set(PERIODS)
    )
    base = reference()
    for period, r in doc["data"].items():
        meta = base[period]["meta"]
        need(r["rows"] == sum(base[period]["daily"]) and r["pairs"] == meta["pairs"])
        need(
            0 <= r["clusters"] <= r["mapped"] <= r["pairs"]
            and set(r["cells"]) == set(SCENES)
        )
        for key, (width, step, _) in SCENES.items():
            groups = r["cells"][key]
            need(groups.keys() == {"fresh", "other"})
            need(sum(c["lists"] for c in groups.values()) <= r["clusters"])
            for label, c in groups.items():
                verify(c, width)
                need(c["lists"] == r["cells"]["daily5"][label]["lists"])
                if step == 1:
                    need(c["pairs"] == (meta["days"] - 7) * c["lists"])
                else:
                    n = meta["days"] - 7
                    need(n // 7 * c["lists"] <= c["pairs"] <= (n + 6) // 7 * c["lists"])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--replay", action="store_true")
    parser.add_argument("--cache", type=Path, default=bank.CACHE)
    args = parser.parse_args()
    need(bank.digest(OUT) == PIN)
    doc = json.loads(OUT.read_bytes())
    audit(doc)
    if args.replay:
        need(replay(args.cache) == doc)
    total = Counter()
    for p in doc["data"].values():
        for c in p["cells"]["daily5"].values():
            total.update(c)
    print("PriceCatcher five outlets", total["lists"], total["entered"], total["group"])


if __name__ == "__main__":
    main()
