"""Store-day coalescing sensitivity on local public retail price observations."""

import argparse
import csv
import hashlib
import json
from collections import Counter, defaultdict
from decimal import Decimal
from itertools import pairwise

from tools.sale_times import require, unique

from . import lantern_flash_panel as flash

PLAN = flash.ROOT / "research/lantern-latch-batch-plan.ko.md"
OUT = flash.ROOT / "results/measured/lantern-latch-batch.json"
PLAN_PIN = "1aa95100f616c29dbd9811825d8bb1d3ab096db4cae0e4e7456444c0c536f28c"
PIN = "d38c50c1bd86ad81edebf24f3fd5fc6f74df378470f5e7a539f9fef8f9874182"
BUDGETS = (256, 512, 1024, 4096)
SLOTS = (1, 4)


def collect(month):
    """Retain item codes internally for accurate serialized lengths."""
    source = flash.SOURCES / f"pricecatcher_{month}.csv"
    require(hashlib.sha256(source.read_bytes()).hexdigest() == flash.MONTHS[month])
    shops = defaultdict(dict)
    size = last = 0
    with source.open(encoding="utf-8-sig") as f:
        reader = csv.reader(f)
        require(next(reader) == ["date", "premise_code", "item_code", "price"])
        for date, seller, ref, price in reader:
            size += 1
            day = int(date[-2:])
            require(date == f"{month}-{day:02}" and last <= day <= 31)
            last = day
            if not 14 <= day <= 30:
                continue
            item = int(ref)
            require(str(item) == ref)
            if day == 14:
                require(item not in shops[seller])
                shops[seller][item] = [0] * 17
            elif item not in shops.get(seller, {}):
                continue
            line = shops[seller][item]
            cents = Decimal(price) * 100
            require(cents == int(cents) > 0 and not line[day - 14])
            line[day - 14] = int(cents)
    return shops.values(), size


def bounds(n, hits, k):
    """Extremal hits if exactly min(n,k) distinct messages survive."""
    require(0 <= hits <= n and k > 0)
    kept = min(k, n)
    return max(0, kept - (n - hits)), min(kept, hits)


def body(day, rows):
    return json.dumps({"day": day, "items": rows}, separators=(",", ":")).encode()


def resends(day, rows):
    """Wire lengths for one copy per item, or resend the cumulative list each time."""
    n = len(rows)
    base = len(body(day, [])) - 1
    sizes = sorted(len(body(day, [row])) - base for row in rows)
    require(base + sum(sizes) == len(body(day, rows)))
    # Assign the largest payload to the fewest copies for the cheapest order.
    single = base * n + sum(sizes)
    least = base * n + sum((n - i) * q for i, q in enumerate(sizes))
    most = base * n + sum((i + 1) * q for i, q in enumerate(sizes))
    return {"single_bytes": single, "resend_low": least, "resend_high": most}


def costs(counts, kind, payload, hits):
    size = len(payload)
    counts[kind + "_bytes"] += size
    counts[kind + "_max"] = max(counts[kind + "_max"], size)
    for cap in BUDGETS:
        if size > cap:
            counts[f"{kind}_fetch_{cap}"] += 1
            counts[f"{kind}_deferred_{cap}"] += hits


def read(payload, day, caps):
    packet = json.loads(payload, object_pairs_hook=unique)
    require(packet["day"] == day)
    return {
        row[0] for row in packet["items"] if row[-1] <= caps[row[0]] < max(row[1:-1])
    }


def score(counts, day, rows, caps, expected):
    """One message per changed item or one per store. Never encode private caps."""
    if not rows:
        require(not expected)
        return
    n, hits = len(rows), len(expected)
    counts.update(batches=1, subscriptions=len(caps), messages=n, hits=hits)
    for k in SLOTS:
        lo, hi = bounds(n, hits, k)
        counts.update({f"low_{k}": lo, f"high_{k}": hi, f"kept_{k}": min(n, k)})
    ids = body(day, [row[0] for row in rows])
    packed = body(day, rows)
    require(read(packed, day, caps) == expected)
    counts.update(resends(day, rows))
    costs(counts, "ids", ids, hits)
    costs(counts, "pairs", packed, hits)


def reconnect(counts, day, panel, i, caps, edited):
    """A previous day with no changes cannot be displaced by another day's message."""
    paths = []
    outcome = set()
    last = set()
    snapshot = set()
    for sku, line in panel.items():
        a, b, c = line[i - 2 : i + 1]
        if not min(a, b, c):
            continue
        counts["triples"] += 1
        cap = caps[sku]
        if c <= cap and (b > cap or a > cap):
            outcome.add(sku)
        if a != b or b != c:
            paths.append([sku, a, b, c])
        # Give the surviving batch a strong reader with the pre-gap price as well.
        if b != c and c <= cap < max(a, b):
            last.add(sku)
        if c <= cap < a:
            snapshot.add(sku)
    counts["all_hits"] += len(outcome)
    if not edited:
        return
    require(last <= outcome and snapshot <= outcome and last | snapshot == outcome)
    packet = body(day, paths)
    # Only for a device known to have missed both observations. This proof
    # cannot distinguish a new crossing on day two from a day-one alert.
    eligible = [row for row in paths if max(row[1:3]) > row[3]]
    filtered = body(day, eligible)
    possible = [[sku, max(a, b), c] for sku, a, b, c in eligible]
    compressed = body(day, possible)
    # Strong control: if the device still has its exact initial catalog,
    # a midpoint no higher than the initial price adds nothing to the maximum.
    sparse = body(
        day, [[sku, c, b] if b > a else [sku, c] for sku, a, b, c in eligible]
    )
    decoded = json.loads(sparse, object_pairs_hook=unique)
    recovered = {
        sku
        for sku, c, *mid in decoded["items"]
        if c <= caps[sku] < max([panel[sku][i - 2], *mid])
    }
    require(
        read(packet, day, caps)
        == read(compressed, day, caps)
        == read(filtered, day, caps)
        == recovered
        == outcome
    )
    counts.update(
        windows=1,
        hits=len(outcome),
        last=len(last),
        snapshot=len(snapshot),
        missed_by_last=len(outcome - last),
        missed_by_snapshot=len(outcome - snapshot),
        history=len(paths),
        possible=len(possible),
    )
    costs(counts, "history", packet, len(outcome))
    costs(counts, "filtered", filtered, len(outcome))
    costs(counts, "possible", compressed, len(outcome))
    costs(counts, "sparse", sparse, len(outcome))


def summarize(shops, yearmonth, size):
    all_prices, drops, two = Counter(), Counter(), Counter()
    census = Counter(rows=size)
    for panel in shops:
        caps = {item: line[0] * 95 // 100 for item, line in panel.items()}
        census.update(sellers=1, watches=len(panel))
        by_day = defaultdict(list)
        for sku, line in sorted(panel.items()):
            for i, (old, current) in enumerate(pairwise(line), 1):
                if old and current:
                    census["adjacent"] += 1
                    if old != current:
                        by_day[i].append([sku, old, current])
        for i in range(1, 17):
            day = yearmonth * 100 + 14 + i
            rows = by_day[i]
            expected = {sku for sku, old, new in rows if old > caps[sku] >= new}
            score(all_prices, day, rows, caps, expected)
            score(drops, day, [r for r in rows if r[1] > r[2]], caps, expected)
            if i % 2 == 0:
                reconnect(two, day, panel, i, caps, bool(rows and by_day[i - 1]))
    return {"input": census, "all": all_prices, "drops": drops, "two": two}


def package(months):
    return {
        "credit": {
            **flash.CREDIT,
            "changes": "Aggregate same-store observations, hypothetical delivery slots and application payload lengths. No price rows or identifiers.",
        },
        "sources": flash.MONTHS,
        "plan": PLAN_PIN,
        "days": [14, 30],
        "cap_pct": 95,
        "slots": list(SLOTS),
        "bytes": list(BUDGETS),
        "months": months,
    }


def validate(months):
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_PIN)
    prior = flash.verify()["months"]
    require(months.keys() == prior.keys())
    for month, result in months.items():
        data = prior[month]
        counts = data["trials"]["95"]["none"][0]["counts"]
        meta = data["input"]
        require(
            result["input"]
            == {
                "rows": meta["source_rows"],
                "sellers": meta["sellers"],
                "watches": meta["observed_on_14th"],
                "adjacent": data["adjacent"],
            }
        )
        for group, ckey in (("all", "changes"), ("drops", "drops")):
            stats = result[group]
            require(stats["hits"] == counts["opportunities"])
            require(stats["messages"] == counts[ckey])
            require(stats["batches"] <= stats["messages"] <= stats["subscriptions"])
            require(
                stats["ids_bytes"]
                < stats["pairs_bytes"]
                <= stats["single_bytes"]
                <= stats["resend_low"]
                <= stats["resend_high"]
            )
            for k in SLOTS:
                require(0 <= stats[f"low_{k}"] <= stats[f"high_{k}"] <= stats["hits"])
                require(
                    stats[f"high_{k}"]
                    <= stats[f"kept_{k}"]
                    <= min(stats["messages"], stats["batches"] * k)
                )
                require(
                    stats["hits"] - stats[f"low_{k}"]
                    <= stats["messages"] - stats[f"kept_{k}"]
                )
        two = result["two"]
        require(two["hits"] == two["last"] + two["missed_by_last"])
        require(two["hits"] == two["snapshot"] + two["missed_by_snapshot"])
        require(two["hits"] <= two["all_hits"] <= counts["opportunities"])
        require(two["hits"] <= two["possible"] <= two["history"] <= two["triples"])
        require(
            two["sparse_bytes"]
            <= two["possible_bytes"]
            <= two["filtered_bytes"]
            <= two["history_bytes"]
        )
        require(two["hits"] <= two["snapshot"] + two["last"])
        require(2 * two["windows"] <= result["all"]["batches"])
        for group in ("all", "drops", "two"):
            stats = result[group]
            require(all(type(v) is int and v >= 0 for v in stats.values()))
            opportunities = stats["windows" if group == "two" else "batches"]
            for kind in (
                ("history", "filtered", "possible", "sparse")
                if group == "two"
                else ("ids", "pairs")
            ):
                largest = stats[kind + "_max"]
                require(largest <= stats[kind + "_bytes"] <= largest * opportunities)
                prev = opportunities
                deferred = stats["hits"]
                for cap in BUDGETS:
                    n = stats.get(f"{kind}_fetch_{cap}", 0)
                    m = stats.get(f"{kind}_deferred_{cap}", 0)
                    require(
                        n <= prev and m <= deferred and (n == 0) == (largest <= cap)
                    )
                    require(n or m == 0)
                    prev, deferred = n, m


def replay():
    months = {}
    for month in flash.MONTHS:
        shops, size = collect(month)
        months[month] = summarize(shops, int(month.replace("-", "")), size)
    validate(months)
    return package(months)


def verify():
    raw = OUT.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == PIN)
    months = json.loads(raw, object_pairs_hook=unique)["months"]
    require(raw == flash.canonical(package(months)))
    validate(months)
    return months


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    saved = verify()
    if parser.parse_args().replay:
        require(flash.canonical(replay()) == OUT.read_bytes())
    for name, report in saved.items():
        print(name, report["all"]["hits"], report["two"]["hits"])
