"""Strict price-drop enrollment replay. Outputs monthly aggregates only."""

import argparse
import csv
import gzip
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

from optional import basis_demand as hist
from optional import unsignalled_history as source
from tools.sale_times import require

OUT = hist.OUT.with_name("rebound-cent.json")
PLAN = hist.PLAN.with_name("rebound-cent-plan.ko.md")
MONTHS = hist.MONTHS
N = 68
MODES = ("all", "plain", "drop", "unsafe")


def schedule(prices, high):
    """Filter observed totals only, retaining original order and counting ties."""
    result = {m: set() for m in MODES}
    for i, price in enumerate(prices):
        result["all"].add(i)
        if sum(q <= price for q in prices[:i]) >= 2:
            continue
        result["plain"].add(i)
        if price < high:
            result["drop"].add(i)
        if price <= high * 95 // 100:
            result["unsafe"].add(i)
    return result


def score(prices, high, limits):
    """Score common notices against private caps. Lose the first due slot, not the first send."""
    schedules = schedule(prices, high)
    results = {}
    for mode, sent in schedules.items():
        stats = Counter(
            posts=len(sent),
            attempts=len(sent) * sum(limits.values()),
            first=0,
            second=0,
            ever=0,
            after_loss=0,
        )
        for limit, weight in limits.items():
            due = [t for t, p in enumerate(prices) if p <= limit]
            if due:
                stats["first"] += weight * (due[0] in sent)
                stats["ever"] += weight * bool(sent.intersection(due))
                stats["after_loss"] += weight * bool(sent.intersection(due[1:]))
            if len(due) > 1:
                stats["second"] += weight * (due[1] in sent)
        results[mode] = stats
    return results


def budgets(bits, daily, item):
    """Low ten bits denote view days. A purchase sets bit ten."""
    if bits >= 1024 or bits.bit_count() < 2:
        return ()
    base = daily[bits.bit_length() - 1][item]
    if not base:
        return ()
    ref = source.amount(base, 0)
    current = source.amount(daily[9].get(item, 0), 0)
    return [
        (name, limit)
        for name, limit in (("new", ref - 1), ("old", ref * 95 // 100))
        if not 0 < current <= limit
    ]


def public_highs(daily):
    """Apply the delivery threshold before taking the maximum."""
    high = {}
    for day in daily:
        for item, p in day.items():
            if p:
                high[item] = max(high.get(item, 0), source.amount(p, 0))
    return high


def compute(root, month):
    path = root / (month + ".csv.gz")
    with path.open("rb") as stream:
        require(
            hashlib.file_digest(stream, "sha256").hexdigest()
            == source.lead.board.MONTHS[month]
        )
    people = defaultdict(dict)
    daily = [{} for _ in range(10)]
    slots = [{} for _ in range(N)]
    initial = set()
    with gzip.open(path, "rt", newline="") as f:
        rows = csv.reader(f)
        require(next(rows) == source.lead.pool.HEADER.split(","))
        for stamp, event, sku, _, _, _, value, owner, _ in rows:
            day = int(stamp[8:10])
            if day > 27 or event != "view" and not (day <= 10 and event == "purchase"):
                continue
            item = int(sku)
            if day <= 10:
                bucket = people[int(owner)]
                bucket[item] = bucket.get(item, 0) | (
                    1024 if event == "purchase" else 1 << (day - 1)
                )
            if event == "view":
                price = source.lead.pool.cents(value)
                if day <= 10:
                    source.merge(daily[day - 1], item, price)
                    initial.add(item)
                else:
                    t = (day - 11) * 4 + int(stamp[11:13]) // 6
                    source.merge(slots[t], item, price)

    high = public_highs(daily)
    limits = {"old": defaultdict(Counter), "new": defaultdict(Counter)}
    for owner, items in people.items():
        if source.lead.pool.assignment("counter-participation", owner)[0] >= 10:
            continue
        for item, bits in items.items():
            for group, limit in budgets(bits, daily, item):
                limits[group][item][limit] += 1
    free = {
        item
        for item in initial
        if source.lead.pool.assignment("unsignalled-products", item)[0] < 5
    }
    prep = len(
        {
            (t // 28, p < 2000, item in free)
            for t, slot in enumerate(slots)
            for item, p in slot.items()
            if item in initial and p
        }
    )
    old = limits["old"]
    new = limits["new"]
    require(new.keys() <= old.keys())
    row = {
        "prep": prep,
        "products": len(new),
        "pairs": sum(sum(c.values()) for c in new.values()),
        "old_pairs": sum(sum(c.values()) for c in old.values()),
        "old_hits": 0,
    }
    row.update({m: Counter() for m in MODES})
    for item, old_limits in old.items():
        prices = [r[3] for r in hist.announcements(slots, item, item in free, 0, 1)]
        row["old_hits"] += sum(
            n for cap, n in old_limits.items() if any(p <= cap for p in prices)
        )
        if item in new:
            require(max(new[item]) < high[item])
            for mode, stats in score(prices, high[item], new[item]).items():
                row[mode].update(stats)
    for mode in MODES:
        stats = row[mode]
        base = 3 * (row["pairs"] + prep) + stats["attempts"]
        stats["requests"] = base + 3 * stats["ever"]
        stats["requests_after_loss"] = base + 3 * stats["after_loss"]
    return row


def load():
    report = json.loads(OUT.read_text())
    require(report["plan_sha256"] == hashlib.sha256(PLAN.read_bytes()).hexdigest())
    rows = report["months"]
    require(set(rows) == set(MONTHS))
    reference = hist.load()
    for month, row in rows.items():
        known = reference[month]["waiver"]
        counts = known["often"]["counts"]
        require(row["prep"] == known["full"]["1"][1] == 12)
        require(
            row["old_pairs"] == counts["pairs"] and row["old_hits"] == counts["hits"]
        )
        require(0 < row["products"] <= row["pairs"] <= row["old_pairs"])
        for mode in MODES:
            stats = row[mode]
            require(all(type(n) is int and n >= 0 for n in stats.values()))
            require(
                stats["second"]
                <= stats["after_loss"]
                <= stats["ever"]
                <= row["all"]["first"]
                <= row["pairs"]
            )
            require(
                stats["first"] <= stats["ever"]
                and stats["after_loss"] <= row["all"]["second"]
            )
            require(
                stats["first"] + stats["second"]
                <= stats["attempts"]
                <= row["pairs"] * N
            )
            require(stats["posts"] <= min(row["products"] * N, stats["attempts"]))
            if mode != "unsafe":
                require(stats["first"] == stats["ever"] == row["all"]["first"])
                require(stats["second"] == stats["after_loss"] == row["all"]["second"])
            base = 3 * (row["pairs"] + row["prep"]) + stats["attempts"]
            require(stats["requests"] == base + 3 * stats["ever"])
            require(stats["requests_after_loss"] == base + 3 * stats["after_loss"])
        for metric in ("posts", "attempts", "requests", "requests_after_loss"):
            values = [row[mode][metric] for mode in MODES]
            require(values == sorted(values, reverse=True))
    return rows


def totals(rows):
    out = {m: Counter() for m in MODES}
    for row in rows.values():
        for m in MODES:
            out[m].update(row[m])
        for key in row.keys() - set(MODES):
            out[key] = out.get(key, 0) + row[key]
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--cosmetics", type=Path, help="Verify by streaming four original .csv.gz files"
    )
    args = parser.parse_args()
    rows = load()
    if args.cosmetics:
        for month in MONTHS:
            require(compute(args.cosmetics, month) == rows[month])
    print(json.dumps(totals(rows), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
