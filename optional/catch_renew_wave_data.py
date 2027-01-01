"""Upper bounds on public quote coalescing in a sparse purchase log. Aggregates only."""

import argparse
import json
from collections import Counter, defaultdict
from datetime import date, datetime
from hashlib import sha256
from pathlib import Path
from typing import NamedTuple
from zipfile import ZipFile

from . import zone_history as source

OUT = source.ROOT / "results/measured/catch-renew-wave-data.json"
PIN = "50d46d1241dfb25bc75ff037f271b60c163bc0515d5f3eb7be158056167c2ba1"
SCOPES = ("national", "state", "prefix")
WINDOWS = (0, 1, 5, 30, 60, 300, 1800, 3600, 86400, 604800, 2419200, None)
ANCHOR = date(2016, 1, 1).toordinal()
PERIODS = {"early": range(14, 26), "late": range(26, 34)}
THRESHOLDS = (1, 5, 10, 20, 50)
CREDIT = source.CREDIT | {
    "changes": "Joined three files. Counted overlapping transactions on delivered single-item orders, tariff mismatches and hypothetical synchronized audiences. No individual rows."
}


def check(ok):
    if not ok:
        raise ValueError("Inconsistent purchase overlap replay")


def sources():
    code = Path(__file__).read_bytes()
    marker = f'\nPIN = "{PIN}"'.encode()
    check(code.count(marker) == 1)
    return {
        "credit": CREDIT,
        "archive": source.ZIP_SHA,
        "loader": source.digest(Path(source.__file__)),
        "script": sha256(code.replace(marker, b'\nPIN = ""')).hexdigest(),
        "seconds": list(WINDOWS),
        "blockOrigin": date.fromordinal(ANCHOR).isoformat(),
    }


class Event(NamedTuple):
    second: int
    row: source.Order


def events(orders, customers, items):
    people = source.index(customers)
    purchases = source.index(orders)
    lines = defaultdict(list)
    for key, *line in items:
        check(key in purchases)
        lines[key].append(line)
    counts = dict.fromkeys(source.OUTCOMES, 0)
    timeline = []
    for key, (who, status, when, _, _, delivery, _) in purchases.items():
        check(who in people)
        parts = lines.get(key, ())
        if status != "delivered":
            counts["notDelivered"] += 1
        elif len(parts) != 1 or parts[0][0] != "1":
            counts["notSingle"] += 1
        elif (row := source.order(when, delivery, parts[0], people[who])) is None:
            counts["invalid"] += 1
        else:
            counts["used"] += 1
            at = datetime.fromisoformat(when)
            # No timezone or host-locale inference from the original wall clock.
            timeline.append(
                Event(
                    row.day * 86400 + 3600 * at.hour + 60 * at.minute + at.second, row
                )
            )
    return sorted(timeline), counts


def groups(timeline, scope, parts):
    buckets = defaultdict(list)
    for event in timeline:
        r = event.row
        key = (r.seller, r.product) + (r.state, r.prefix)[: SCOPES.index(scope)]
        key += (r.price, r.cost, r.buyer)[:parts]
        buckets[key].append(event)
    return list(buckets.values())


def batches(bucket, seconds):
    """Minimum count of disjoint batches of time span at most seconds for one key."""
    first = 0
    if seconds is not None:
        for i, e in enumerate(bucket):
            if e.second - bucket[first].second > seconds:
                yield bucket[first:i]
                first = i
    if bucket:
        yield bucket[first:]


def peak(bucket, seconds):
    """Largest distinct-buyer burst in any rolling window, not just anchored ones."""
    start = best = 0
    seen = Counter()
    for e in bucket:
        seen[e.row.buyer] += 1
        while seconds is not None and e.second - bucket[start].second > seconds:
            k = bucket[start].row.buyer
            seen[k] -= 1
            if not seen[k]:
                del seen[k]
            start += 1
        best = max(best, len(seen))
    return best


def coarse(cells, seconds):
    out = dict.fromkeys(
        (
            "groups",
            "multiBuyer",
            "multiBuyerOrders",
            "priceConflict",
            "feeConflict",
            "totalConflict",
            "feeOnly",
        ),
        0,
    )
    for bucket in cells:
        for g in batches(bucket, seconds):
            out["groups"] += 1
            if len(g) < 2 or len({e.row.buyer for e in g}) < 2:
                continue
            prices = {e.row.price for e in g}
            costs = {e.row.cost for e in g}
            totals = {e.row.price + e.row.cost for e in g}
            out["multiBuyer"] += 1
            out["multiBuyerOrders"] += len(g)
            out["priceConflict"] += len(prices) > 1
            out["feeConflict"] += len(costs) > 1
            out["totalConflict"] += len(totals) > 1
            out["feeOnly"] += len(prices) == 1 and len(costs) > 1
    return out


def snapshot(buckets, seconds):
    out = coarse(buckets[0], seconds)
    for k, cells in zip(
        ("byUnit", "byBoth", "byBothAndBuyer"), buckets[1:], strict=True
    ):
        out[k] = sum(1 for bucket in cells for _ in batches(bucket, seconds))
    out["maxExactBuyers"] = max(
        (peak(bucket, seconds) for bucket in buckets[2]), default=0
    )
    return out


def synchronized(cells, days):
    # One hypothetical common alert per product per fixed block after delivery.
    sizes = Counter()
    for bucket in cells:
        blocks = defaultdict(set)
        for e in bucket:
            blocks[(e.row.delivered - ANCHOR) // days].add(e.row.buyer)
        sizes.update(len(buyers) for buyers in blocks.values())
    return {
        "signals": sum(sizes.values()),
        "watches": sum(n * v for n, v in sizes.items()),
        "peak": max(sizes, default=0),
        "atLeast": {
            str(n): {
                "signals": sum(v for i, v in sizes.items() if i >= n),
                "watches": sum(i * v for i, v in sizes.items() if i >= n),
            }
            for n in (2, 10, 100)
        },
    }


def targeting(cells):
    """Choose future groups by the preceding 28 days alone. Score empty groups too."""
    totals = {}
    for period, indices in PERIODS.items():
        stats = totals[period] = {
            "first": date.fromordinal(ANCHOR + 28 * indices.start).isoformat(),
            "last": date.fromordinal(ANCHOR + 28 * indices.stop - 1).isoformat(),
            "signals": 0,
            "watches": 0,
            "denseSignals": 0,
            "denseWatches": 0,
            "byPrevious": {
                str(n): dict.fromkeys(
                    ("selected", "active", "watches", "denseSignals", "denseWatches"), 0
                )
                for n in THRESHOLDS
            },
        }
        for bucket in cells:
            blocks = defaultdict(set)
            for e in bucket:
                key = (e.row.delivered - ANCHOR) // 28
                if indices.start - 1 <= key < indices.stop:
                    blocks[key].add(e.row.buyer)
            for key, buyers in blocks.items():
                if key in indices:
                    stats["signals"] += 1
                    stats["watches"] += len(buyers)
                    stats["denseSignals"] += len(buyers) >= 10
                    stats["denseWatches"] += len(buyers) if len(buyers) >= 10 else 0
                if key + 1 in indices:
                    following = len(blocks.get(key + 1, ()))
                    for n in THRESHOLDS:
                        if len(buyers) < n:
                            break
                        row = stats["byPrevious"][str(n)]
                        row["selected"] += 1
                        row["active"] += following > 0
                        row["watches"] += following
                        row["denseSignals"] += following >= 10
                        row["denseWatches"] += following if following >= 10 else 0
    return totals


def label(seconds):
    return "all" if seconds is None else str(seconds)


def panel(timeline, scope):
    buckets = [groups(timeline, scope, p) for p in range(4)]
    return {
        "arrival": {label(s): snapshot(buckets, s) for s in WINDOWS},
        "synchronized": {str(d): synchronized(buckets[0], d) for d in (1, 7, 28)},
        "targeting": targeting(buckets[0]),
    }


def replay(path=source.SOURCE):
    check(source.digest(path) == source.ZIP_SHA)
    with ZipFile(path) as z:
        check(len(set(z.namelist())) == len(z.namelist()))
        timeline, counts = events(*(source.read(z, n) for n in source.HEADERS))
        # Validate the join independently against the earlier day-level analysis.
        base, summary = source.purchase_rows(
            *(source.read(z, n) for n in source.HEADERS)
        )
        check(
            counts == summary["outcomes"]
            and Counter(x.row for x in timeline) == Counter(base)
        )
    doc = {
        "sources": sources(),
        "filter": counts,
        "buyers": len({e.row.buyer for e in timeline}),
        "panels": {k: panel(timeline, k) for k in SCOPES},
    }
    audit(doc)
    return doc


def audit(doc):
    check(doc["sources"] == sources())
    check(
        doc["filter"]
        == {"used": 86835, "notDelivered": 2963, "notSingle": 9635, "invalid": 8}
    )
    n = doc["filter"]["used"]
    check(1 <= doc["buyers"] <= n and set(doc["panels"]) == set(SCOPES))
    previous_scope = None
    fields = ("groups", "byUnit", "byBoth", "byBothAndBuyer")
    for scope in SCOPES:
        p = doc["panels"][scope]
        check(set(p["arrival"]) == set(map(label, WINDOWS)))
        check(set(p["synchronized"]) == {"1", "7", "28"})
        prev = None
        for s in WINDOWS:
            row = p["arrival"][label(s)]
            check(all(type(v) is int and v >= 0 for v in row.values()))
            check(
                0
                < row["groups"]
                <= row["byUnit"]
                <= row["byBoth"]
                <= row["byBothAndBuyer"]
                <= n
            )
            check(1 <= row["maxExactBuyers"] <= doc["buyers"])
            check(
                row["multiBuyer"] <= row["groups"]
                and 2 * row["multiBuyer"] <= row["multiBuyerOrders"] <= n
            )
            check(row["feeOnly"] <= row["totalConflict"] <= row["multiBuyer"])
            check(row["feeOnly"] <= row["feeConflict"] <= row["multiBuyer"])
            check(row["priceConflict"] + row["feeOnly"] <= row["multiBuyer"])
            if prev:
                check(all(prev[k] >= row[k] for k in fields))
                check(prev["maxExactBuyers"] <= row["maxExactBuyers"])
            if previous_scope:
                coarser = previous_scope["arrival"][label(s)]
                check(all(coarser[k] <= row[k] for k in fields))
                check(coarser["maxExactBuyers"] >= row["maxExactBuyers"])
            prev = row
        for b in p["synchronized"].values():
            w, g = b["watches"], b["signals"]
            check(0 < g <= w <= n and w <= b["peak"] * g)
            for threshold in (2, 10, 100):
                high = b["atLeast"][str(threshold)]
                check(0 <= high["watches"] <= w and 0 <= high["signals"] <= g)
                check(
                    high["signals"] * threshold
                    <= high["watches"]
                    <= high["signals"] * b["peak"]
                )
                check((high["signals"] > 0) == (b["peak"] >= threshold))
                w, g = high["watches"], high["signals"]
        check(set(p["targeting"]) == set(PERIODS))
        for b in p["targeting"].values():
            check(
                0 < b["signals"] <= b["watches"] <= p["synchronized"]["28"]["watches"]
            )
            check(0 <= b["denseSignals"] * 10 <= b["denseWatches"] <= b["watches"])
            check(set(b["byPrevious"]) == set(map(str, THRESHOLDS)))
            previous = None
            for n_prev in THRESHOLDS:
                selected = b["byPrevious"][str(n_prev)]
                check(
                    0
                    <= selected["denseSignals"]
                    <= selected["active"]
                    <= selected["selected"]
                )
                check(
                    selected["active"] <= b["signals"]
                    and selected["active"] <= selected["watches"] <= b["watches"]
                )
                check(
                    selected["denseSignals"] * 10
                    <= selected["denseWatches"]
                    <= selected["watches"]
                )
                check(
                    selected["denseWatches"] <= b["denseWatches"]
                    and selected["denseSignals"] <= b["denseSignals"]
                )
                if previous:
                    check(all(selected[k] <= previous[k] for k in selected))
                previous = selected
        previous_scope = p


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--raw", action="store_true")
    args = parser.parse_args()
    raw = OUT.read_bytes()
    check(sha256(raw).hexdigest() == PIN)
    doc = json.loads(raw)
    audit(doc)
    if args.raw:
        check(replay() == doc)
    print(
        "Olist public quote upper bounds", doc["panels"]["state"]["arrival"]["60"], PIN
    )


if __name__ == "__main__":
    main()
