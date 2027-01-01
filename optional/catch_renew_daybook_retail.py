"""Replay store snapshots, bounded pages and missing prices in three PriceCatcher quarters."""

import argparse
import json
from collections import defaultdict

from . import catch_renew_bank as bank

PLAN = bank.PLAN.with_name("catch-renew-daybook-retail-plan.ko.md")
OUT = bank.OUT.with_name("catch-renew-daybook-retail.json")
PLAN_HASH = "683085e0746eaa6ed12eed3118a3d5b5b883a2066fc401618627b65114ab5f72"
PIN = "a48320cc8e07f296bcb50025841bf52fb6abe58a692476ab3bc44e84d57aece7"
YEARS = (2024, 2025, 2026)
WIDTHS = (10, 20, 50)
LIMITS = (1, 5, *WIDTHS)
MASKS = ("earlier", "yesterday")
COUNTS = (
    "positiveDays",
    "oldEnough",
    "complete",
    "under",
    "knownYes",
    "knownNo",
    "unresolved",
    "completeUnder",
    "entered",
    "eligible",
)
METHODS = (
    "items",
    "store",
    "keepItems",
    "keepStore",
    "keepPage20",
    *(f"page{n}" for n in WIDTHS),
    *(f"first{n}" for n in WIDTHS),
)
CREDIT = {
    "dataset": "Malaysia PriceCatcher, KPDN and DOSM",
    "catalog": "https://data.gov.my/data-catalogue/pricecatcher",
    "license": "https://creativecommons.org/licenses/by/4.0/",
    "monthly": "https://storage.data.gov.my/pricecatcher/",
    "changes": "Positive unit prices in sen grouped by store and item. Synthetic watch conditions, page order and missing-day trials. Aggregates only.",
}


def need(ok):
    if not ok:
        raise ValueError("Inconsistent PriceCatcher store replay")


def blank():
    return {
        "counts": dict.fromkeys(COUNTS, 0),
        "stores": 0,
        "emptyStoreDays": 0,
        "costs": {
            m: {"requests": 0, "rows": 0, "verified": 0, "supported": 0}
            for m in METHODS
        },
        "limited": {str(n): 0 for n in LIMITS},
        "copy": {k: [0] * 4 for k in MASKS},
    }


def schedule(data, store, days):
    """Return the rank observed on a queried store-day for each code. Zero is missing."""
    prices = [[] for _ in range(days)]
    for key in sorted(store):
        row = store[key]
        need(len(row) == days)
        for day, v in enumerate(row):
            if v > 0:
                prices[day].append(key)
    data["stores"] += 1
    costs = data["costs"]
    ranks = {k: [0] * days for k in store}
    opened = next((i for i, x in enumerate(prices) if x), days)
    for day in range(1, days):
        prev, today = prices[day - 1 : day + 1]
        if day > opened:
            costs["keepStore"]["requests"] += 1
            costs["keepPage20"]["requests"] += max(1, (len(today) + 19) // 20)
            costs["keepStore"]["rows"] += len(today)
            costs["keepPage20"]["rows"] += len(today)
        if not prev:
            continue
        n, k = len(prev), len(today)
        data["emptyStoreDays"] += not k
        costs["items"]["requests"] += n
        costs["items"]["rows"] += len(set(prev).intersection(today))
        costs["store"]["requests"] += 1
        costs["store"]["rows"] += k
        for limit in LIMITS:
            data["limited"][str(limit)] += min(limit, n)
        for width in WIDTHS:
            page = costs[f"page{width}"]
            page["requests"] += max(1, (k + width - 1) // width)
            page["rows"] += k
            first = costs[f"first{width}"]
            first["requests"] += 1
            first["rows"] += min(k, width)
        for pos, code in enumerate(today, 1):
            ranks[code][day] = pos
    return ranks, opened


def mask(copies, week, threshold, cap, hits, truth):
    """Change one of the six days that has an immediately prior, known price."""
    for i in range(1, 7):
        revised = hits - (week[i] >= threshold) + (week[i - 1] >= threshold)
        yesterday = week[5] if i == 6 else week[6]
        selected = yesterday > cap and revised >= 5
        copies["yesterday" if i == 6 else "earlier"][
            2 * int(not truth) + int(not selected)
        ] += 1


def assess(data, row, rank, opened):
    counts, costs = data["counts"], data["costs"]
    first = None
    run = 0
    for day, price in enumerate(row):
        if price <= 0:
            run = 0
            continue
        run += 1
        counts["positiveDays"] += 1
        if first is None:
            first = day
            cap = 95 * price // 100
            drop = (5 * price + 99) // 100
            costs["keepItems"]["requests"] += len(row) - day - 1
        else:
            costs["keepItems"]["rows"] += 1
        if day < first + 7:
            continue
        counts["oldEnough"] += 1
        counts["complete"] += run >= 8
        if price > cap:
            continue
        counts["under"] += 1
        week = row[day - 7 : day]
        yesterday = week[6]
        target = price + drop
        hits = sum(v >= target for v in week)
        eligible = yesterday > cap and hits >= 5
        if eligible:
            counts["knownYes"] += 1
        elif 0 < yesterday <= cap or sum(0 < v < target for v in week) >= 3:
            counts["knownNo"] += 1
        else:
            counts["unresolved"] += 1
        if run >= 8:
            counts["completeUnder"] += 1
            counts["entered"] += yesterday > cap
            mask(data["copy"], week, target, cap, hits, eligible)
        if not eligible:
            continue
        counts["eligible"] += run >= 8
        verify_prices(costs, row, day, first, opened, rank, week, target, run >= 8)


def verify_prices(costs, row, day, first, opened, rank, week, target, complete):
    # A known-positive week may include holes. Count only rows actually fetched.
    window = rank[day - 7 : day]

    def ok(available):
        return (
            available[-1]
            and sum(
                have and v >= target for have, v in zip(available, week, strict=True)
            )
            >= 5
        )

    def mark(method, accepted):
        costs[method]["supported"] += accepted
        if complete:
            costs[method]["verified"] += accepted

    mark("items", ok([j > 0 and row[j - 1] > 0 for j in range(day - 7, day)]))
    mark("keepItems", ok([j > first for j in range(day - 7, day)]))
    standing = ok([j > opened for j in range(day - 7, day)])
    mark("keepStore", standing)
    mark("keepPage20", standing)
    full = ok([p > 0 for p in window])
    mark("store", full)
    for width in WIDTHS:
        mark(f"page{width}", full)
        mark(f"first{width}", ok([0 < p <= width for p in window]))


def score(panel, days):
    data = blank()
    shops = defaultdict(dict)
    for (shop, code), row in panel.items():
        shops[shop][code] = row
    for store in shops.values():
        ranks, opened = schedule(data, store, days)
        for k, row in store.items():
            assess(data, row, ranks[k], opened)
    return data


def inputs():
    need(bank.digest(PLAN) == PLAN_HASH and bank.digest(bank.OUT) == bank.PIN)
    tables = json.loads(bank.OUT.read_bytes())["data"]
    return {str(year): tables[f"{year}Q3"]["meta"] for year in YEARS}


def replay():
    known = inputs()
    results = {}
    for year in YEARS:
        panel, dates, meta, _ = bank.read(bank.CACHE, year, 3)
        need(known[str(year)] == meta)
        results[str(year)] = score(panel, len(dates))
        del panel
        print(year, results[str(year)]["counts"], flush=True)
    return {
        "credit": CREDIT,
        "plan": PLAN_HASH,
        "reference": bank.PIN,
        "months": known,
        "order": ["truePositive", "falseNegative", "falsePositive", "trueNegative"],
        "quarters": results,
    }


def validate(data):
    known = inputs()
    need(data["credit"] == CREDIT and data["months"] == known)
    need(data["plan"] == PLAN_HASH and data["reference"] == bank.PIN)
    need(
        data["order"]
        == ["truePositive", "falseNegative", "falsePositive", "trueNegative"]
    )
    need(data["quarters"].keys() == known.keys())
    for year, d in data["quarters"].items():
        meta = known[year]
        need(
            not meta["excluded"]
            and all(
                not any(s[x] for x in ("duplicates", "zero", "conflicts"))
                for s in meta["sources"]
            )
        )
        n, c = d["counts"], d["costs"]
        need(n.keys() == set(COUNTS) and c.keys() == set(METHODS))
        need(all(type(x) is int and x >= 0 for x in n.values()))
        need(n["positiveDays"] == sum(s["rows"] for s in meta["sources"]))
        need(
            0
            <= n["eligible"]
            <= n["entered"]
            <= n["completeUnder"]
            <= n["complete"]
            <= n["oldEnough"]
            <= n["positiveDays"]
        )
        need(
            n["eligible"] <= n["knownYes"]
            and n["completeUnder"] <= n["knownYes"] + n["knownNo"]
        )
        need(
            n["under"]
            == n["knownYes"] + n["knownNo"] + n["unresolved"]
            <= n["oldEnough"]
        )
        need(d["copy"].keys() == set(MASKS))
        for k, mult in zip(MASKS, (5, 1), strict=True):
            cell = d["copy"][k]
            need(len(cell) == 4 and all(type(x) is int and x >= 0 for x in cell))
            need(
                sum(cell) == mult * n["completeUnder"]
                and sum(cell[:2]) == mult * n["eligible"]
            )
        need(0 < d["stores"] <= meta["pairs"])
        need(
            0
            <= d["emptyStoreDays"]
            <= c["store"]["requests"]
            <= d["stores"] * (meta["days"] - 1)
        )
        need(0 <= c["items"]["verified"] <= c["store"]["verified"] <= n["eligible"])
        need(0 <= c["items"]["rows"] <= c["store"]["rows"] <= n["positiveDays"])
        need(c["items"]["rows"] <= c["items"]["requests"] <= n["positiveDays"])
        for row in c.values():
            need(row.keys() == {"requests", "rows", "verified", "supported"})
            need(all(type(x) is int and x >= 0 for x in row.values()))
            need(
                row["verified"] <= n["eligible"]
                and row["verified"] <= row["supported"] <= n["knownYes"]
            )
            need(row["supported"] - row["verified"] <= n["knownYes"] - n["eligible"])
        need(c["keepItems"]["rows"] == n["positiveDays"] - meta["pairs"])
        need(c["keepItems"]["requests"] >= c["items"]["requests"])
        need(
            c["keepPage20"]["requests"]
            >= c["keepStore"]["requests"]
            >= c["store"]["requests"]
        )
        for field in ("supported", "verified", "rows"):
            need(
                c["items"][field]
                <= c["store"][field]
                <= c["keepStore"][field]
                == c["keepPage20"][field]
            )
            need(c["items"][field] <= c["keepItems"][field] <= c["keepStore"][field])
        need(d["limited"].keys() == {str(n) for n in LIMITS})
        last = c["store"]["requests"]
        for limit in LIMITS:
            k = d["limited"][str(limit)]
            need(
                last <= k <= min(c["items"]["requests"], limit * c["store"]["requests"])
            )
            last = k
        need(d["limited"]["1"] == c["store"]["requests"])
        prior = rows = 0
        for width in WIDTHS:
            page, front = c[f"page{width}"], c[f"first{width}"]
            need(
                page["supported"] == c["store"]["supported"]
                and front["supported"] <= page["supported"]
                and page["verified"] == c["store"]["verified"]
                and page["rows"] == c["store"]["rows"]
            )
            need(page["requests"] >= front["requests"] == c["store"]["requests"])
            need(prior <= front["verified"] <= page["verified"])
            need(rows <= front["rows"] <= min(page["rows"], front["requests"] * width))
            prior, rows = front["verified"], front["rows"]


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument(
        "--daily",
        action="store_true",
        help="Rebuild from nine local monthly files and compare",
    )
    args = cli.parse_args()
    need(bank.digest(OUT) == PIN)
    d = json.loads(OUT.read_bytes())
    validate(d)
    if args.daily:
        need(d == replay())
    for k, v in d["quarters"].items():
        print(k, v["counts"]["eligible"], "eligible", v["costs"]["store"])


if __name__ == "__main__":
    main()
