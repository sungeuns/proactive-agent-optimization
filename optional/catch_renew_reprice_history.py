"""Offline Olist seller-scope replay. Optional recomputation from the original ZIP.

A subsequent purchase selects a potential fee rule's scope, never a watcher or
a probe. No actual fee change, enrollment or simultaneous quote was observed.
"""

import argparse
import json
from collections import Counter, defaultdict
from datetime import date
from zipfile import ZipFile

from . import zone_history as source

OUT = source.ROOT / "results/measured/catch-renew-reprice-history.json"
PIN = "a88236c3439bb9bae2509f0d2371626f4a891ae82b65f69d9f33c5823ee01c1d"
CREDIT = source.CREDIT | {
    "changes": "Simulated scoped freight cuts on older single-line orders and checked representative carts against later demand. Aggregates only."
}
WINDOWS = {"first": "2018-04-01", "heldOut": "2018-08-01"}
BUDGETS = (1, 3, 10)
SHAPES = ("area", "sku", "pair")
STRATA = ("oneToTen", "elevenTo49", "fiftyPlus")
GROUPS = ("all", *STRATA)
RANKS = ("popular", "recent", "spread")
COUNTS = (
    "sellers",
    "watches",
    "pairs",
    "variedFees",
    "subsequent",
    "targetCells",
    "targets",
    "bothSeenButSeparate",
)
MEASURES = (
    "sellers",
    "events",
    "shop",
    "area",
    "sku",
    "narrower",
    "affected",
    "single",
    "ten",
    "hundred",
    "shopCells",
    "areaCells",
    "skuCells",
)
HITS = ("events", "affected", "ceiling", "cartChecks", "sampled")
BINS = (1, 7, 28)
COHORT = ("batches", "shop", "sku", "area", "affected")


def need(ok):
    if not ok:
        raise ValueError("Unexpected fee replay evidence")


def bucket(n):
    return STRATA[0 if n <= 10 else 1 if n < 50 else 2]


def key(cell, shape):
    if shape == "area":
        return cell[1]
    if shape == "sku":
        return cell[0]
    if shape == "pair":
        return cell
    raise ValueError("Unknown shape")


def select(history, limit):
    """Cap every policy at the same number of distinct old product-state pairs."""
    counts = Counter((r.product, r.state) for r in history)
    last = defaultdict(int)
    for r in history:
        cell = (r.product, r.state)
        last[cell] = max(last[cell], r.day)
    popular = sorted(counts, key=lambda c: (-counts[c], -last[c], c))
    recent = sorted(counts, key=lambda c: (-last[c], -counts[c], c))
    # Weight each of SKU, region and pair by one unit per historical watch.
    load1 = Counter()
    load2 = Counter()
    for (item, area), n in counts.items():
        load1[item] += n
        load2[area] += n
    left = set(counts)
    spread = []
    while left and len(spread) < limit:
        chosen = min(
            left,
            key=lambda c: (
                -(load1[c[0]] + load2[c[1]] + counts[c]),
                -counts[c],
                -last[c],
                c,
            ),
        )
        spread.append(chosen)
        left.remove(chosen)
        load1[chosen[0]] = load2[chosen[1]] = 0
    return {"popular": popular[:limit], "recent": recent[:limit], "spread": spread}


def blank():
    return {
        "volume": dict.fromkeys(COUNTS, 0),
        "businesses": dict.fromkeys(("ten", "hundred", "equal", "lessThanTwo"), 0),
        "coalesced": {str(t): dict.fromkeys(COHORT, 0) for t in BINS},
        "fees": {
            s: {
                "totals": dict.fromkeys(MEASURES, 0),
                "probes": {
                    str(k): {r: dict.fromkeys(HITS, 0) for r in RANKS} for k in BUDGETS
                },
            }
            for s in SHAPES
        },
    }


def add(row, values):
    for k, v in values.items():
        row[k] += v


def campaigns(weights, first, days):
    """Share one wake per recipient per period, retaining every changed cell."""
    groups = defaultdict(set)
    for cell, when in first.items():
        groups[when // days].add(cell)
    totals = Counter(batches=len(groups))
    for changes in groups.values():
        products = {c[0] for c in changes}
        states = {c[1] for c in changes}
        for c, w in weights.items():
            totals["shop"] += w
            totals["sku"] += w * (c[0] in products)
            totals["area"] += w * (c[1] in states)
            totals["affected"] += w * (c in changes)
    return totals


def seller(rows, events, views, day):
    """Evaluate a fixed historical panel against distinct future scope keys."""
    weights = Counter((r.product, r.state) for r in rows)
    distinct = set(weights)
    fee = defaultdict(set)
    for r in rows:
        fee[(r.product, r.state)].add(r.cost)
    panels = select(rows, max(BUDGETS))
    next_pairs = {(r.product, r.state) for r in events}
    targets = next_pairs & distinct
    first = {}
    for event in events:
        c = (event.product, event.state)
        if c in targets:
            first[c] = min(first.get(c, 28), event.day - day)
    for period in BINS:
        grouped = campaigns(weights, first, period)
        for view in views:
            add(view["coalesced"][str(period)], grouped)
    hist = {s: Counter(key(c, s) for c in distinct) for s in SHAPES}
    volume = {
        "sellers": 1,
        "watches": len(rows),
        "pairs": len(weights),
        "variedFees": sum(len(f) > 1 for f in fee.values()),
        "subsequent": len(events),
        "targetCells": len(next_pairs),
        "targets": len(targets),
        "bothSeenButSeparate": sum(
            a in hist["sku"] and b in hist["area"] for a, b in next_pairs - distinct
        ),
    }
    for view in views:
        add(view["volume"], volume)
    for shape in SHAPES:
        new = {key(c, shape) for c in next_pairs}
        loads = Counter(key((r.product, r.state), shape) for r in rows)
        matched = new & set(loads)
        totals = Counter(sellers=int(bool(matched)), events=len(matched))
        for m in matched:
            own = loads[m]
            totals["shop"] += len(rows)
            totals["affected"] += own
            totals["shopCells"] += len(weights)
            totals["single"] += int(own == 1)
            totals["ten"] += int(10 * own <= len(rows))
            totals["hundred"] += int(100 * own <= len(rows))
            if shape == "pair":
                sku, area = m
                a = sum(v for (_, b), v in weights.items() if b == area)
                p = sum(v for (i, _), v in weights.items() if i == sku)
                totals["area"] += a
                totals["sku"] += p
                totals["narrower"] += min(a, p)
                totals["areaCells"] += hist["area"][area]
                totals["skuCells"] += hist["sku"][sku]
        for view in views:
            add(view["fees"][shape]["totals"], totals)
            if shape == "pair" and totals["events"]:
                sh, affected = totals["shop"], totals["affected"]
                add(
                    view["businesses"],
                    {
                        "ten": int(sh >= 10 * affected),
                        "hundred": int(sh >= 100 * affected),
                        "equal": int(sh == affected),
                        "lessThanTwo": int(sh < 2 * affected),
                    },
                )
        for n in BUDGETS:
            for name, cells in panels.items():
                covered = {key(c, shape) for c in cells[:n]}
                found = covered & matched
                hit = {
                    "events": len(found),
                    "affected": sum(loads[k] for k in found),
                    "ceiling": min(n, len(matched)),
                    "cartChecks": len(new) * min(n, len(distinct)),
                    "sampled": min(n, len(distinct)),
                }
                for view in views:
                    add(view["fees"][shape]["probes"][str(n)][name], hit)


def trial(orders, day):
    old = defaultdict(list)
    later = defaultdict(list)
    for row in orders:
        if day - 90 <= row.day < day and row.delivered < day and row.cost >= 100:
            old[row.seller].append(row)
        if day <= row.day < day + 28:
            later[row.seller].append(row)
    d = {group: blank() for group in GROUPS}
    for name, rows in old.items():
        size = len({(r.product, r.state) for r in rows})
        seller(rows, later.get(name, ()), [d["all"], d[bucket(size)]], day)
    return {
        "demand": sum(map(len, later.values())),
        "nextSellers": len(later),
        "common": len(set(old) & set(later)),
        "groups": d,
    }


def calculate():
    need(source.digest(source.SOURCE) == source.ZIP_SHA)
    with ZipFile(source.SOURCE) as z:
        need(len(set(z.namelist())) == len(z.namelist()))
        records, counts = source.purchase_rows(
            *(source.read(z, k) for k in source.HEADERS)
        )
    return {
        "credit": CREDIT,
        "sourceSha256": source.ZIP_SHA,
        "used": counts["outcomes"]["used"],
        "periods": {
            stamp: trial(records, date.fromisoformat(stamp).toordinal())
            for stamp in WINDOWS.values()
        },
    }


def check_sums(d, parts):
    if type(d) is int:
        need(
            d >= 0 and all(type(x) is int and x >= 0 for x in parts) and d == sum(parts)
        )
    else:
        need(
            type(d) is dict
            and all(type(x) is dict and x.keys() == d.keys() for x in parts)
        )
        for key_, value in d.items():
            check_sums(value, [p[key_] for p in parts])


def validate_group(group):
    need(
        set(group) == {"volume", "fees", "businesses", "coalesced"}
        and set(group["fees"]) == set(SHAPES)
    )
    v = group["volume"]
    need(set(v) == set(COUNTS))
    need(v["sellers"] <= v["pairs"] <= v["watches"])
    need(v["variedFees"] <= v["pairs"] and v["targets"] <= v["pairs"])
    need(v["targets"] + v["bothSeenButSeparate"] <= v["targetCells"] <= v["subsequent"])
    for shape in SHAPES:
        section = group["fees"][shape]
        t = section["totals"]
        need(set(section) == {"totals", "probes"} and set(t) == set(MEASURES))
        need(
            t["sellers"] <= min(v["sellers"], t["events"])
            and t["events"] <= v["targetCells"]
        )
        need(
            t["events"] <= t["affected"] <= t["shop"] and t["affected"] <= v["watches"]
        )
        need(t["events"] <= t["shopCells"] <= t["shop"])
        need(t["hundred"] <= t["ten"] <= t["events"] and t["single"] <= t["events"])
        need(t["affected"] >= 2 * t["events"] - t["single"])
        if shape == "pair":
            need(v["targets"] == t["events"])
            for field in ("area", "sku"):
                need(t["affected"] <= t["narrower"] <= t[field] <= t["shop"])
                need(t["events"] <= t[field + "Cells"] <= min(t["shopCells"], t[field]))
        else:
            need(
                all(
                    t[k] == 0
                    for k in ["area", "sku", "narrower", "areaCells", "skuCells"]
                )
            )
        need(set(section["probes"]) == set(map(str, BUDGETS)))
        last = {}
        for n in BUDGETS:
            stats = section["probes"][str(n)]
            need(set(stats) == set(RANKS))
            for name, hit in stats.items():
                need(set(hit) == set(HITS))
                need(
                    hit["events"]
                    <= hit["ceiling"]
                    <= min(t["events"], n * t["sellers"])
                )
                need(hit["events"] <= hit["affected"] <= t["affected"])
                need(t["events"] - hit["events"] <= t["affected"] - hit["affected"])
                need(
                    v["sellers"] <= hit["sampled"] <= min(n * v["sellers"], v["pairs"])
                )
                need(hit["sampled"] == stats["popular"]["sampled"])
                need(t["events"] <= hit["cartChecks"] <= n * v["targetCells"])
                need(hit["cartChecks"] == stats["popular"]["cartChecks"])
                need(hit["ceiling"] == stats["popular"]["ceiling"])
                need(all(hit[k] >= last.get(name, {}).get(k, 0) for k in HITS))
                last[name] = hit
    t = group["fees"]["pair"]["totals"]
    b = group["businesses"]
    need(set(b) == {"ten", "hundred", "equal", "lessThanTwo"})
    need(
        b["hundred"] <= b["ten"]
        and b["equal"] <= b["lessThanTwo"]
        and b["ten"] + b["lessThanTwo"] <= t["sellers"]
    )
    last = t | {"batches": t["events"]}
    need(set(group["coalesced"]) == set(map(str, BINS)))
    for period in BINS:
        row = group["coalesced"][str(period)]
        need(set(row) == set(COHORT))
        need(row["affected"] == t["affected"] and row["batches"] >= t["sellers"])
        need(all(row[k] <= last[k] for k in COHORT))
        need(all(row["affected"] <= row[k] <= row["shop"] for k in ("area", "sku")))
        last = row
    need(last["batches"] == t["sellers"] and last["shop"] <= v["watches"])


def validate(data):
    need(set(data) == {"credit", "sourceSha256", "used", "periods"})
    need(
        data["credit"] == CREDIT
        and data["sourceSha256"] == source.ZIP_SHA
        and data["used"] == 86835
    )
    need(set(data["periods"]) == set(WINDOWS.values()))
    for p in data["periods"].values():
        need(set(p) == {"demand", "nextSellers", "common", "groups"})
        g = p["groups"]
        need(set(g) == set(GROUPS))
        check_sums(g["all"], [g[k] for k in STRATA])
        for group in g.values():
            validate_group(group)
        need(
            0 < p["common"] <= p["nextSellers"] <= p["demand"]
            and p["common"] <= g["all"]["volume"]["sellers"]
        )
        need(g["all"]["volume"]["subsequent"] <= p["demand"])
        need(
            g["oneToTen"]["volume"]["pairs"] <= 10 * g["oneToTen"]["volume"]["sellers"]
        )
        need(
            11 * g["elevenTo49"]["volume"]["sellers"]
            <= g["elevenTo49"]["volume"]["pairs"]
            <= 49 * g["elevenTo49"]["volume"]["sellers"]
        )
        need(
            50 * g["fiftyPlus"]["volume"]["sellers"]
            <= g["fiftyPlus"]["volume"]["pairs"]
        )
        pair = g["oneToTen"]["fees"]["pair"]
        need(pair["probes"]["10"]["popular"]["events"] == pair["totals"]["events"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--crosscheck", action="store_true")
    args = parser.parse_args()
    need(source.digest(OUT) == PIN)
    data = json.loads(OUT.read_bytes())
    validate(data)
    if args.crosscheck:
        need(data == calculate())
    for key_, p in data["periods"].items():
        s = p["groups"]["all"]["fees"]["pair"]
        print(
            key_,
            s["totals"]["events"],
            "product-region events,",
            s["probes"]["3"]["popular"]["events"],
            "found with three probes",
        )


if __name__ == "__main__":
    main()
