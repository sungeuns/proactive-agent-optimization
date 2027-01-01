"""An aggregate-only cost replay on observed 15-minute price changes."""

import argparse
import csv
import gzip
import hashlib
import json
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import timedelta
from multiprocessing import get_context
from pathlib import Path

from optional import pool_interest as p

OUT = p.REPORT.with_name("stream-interest.json")
SLOTS = 14 * 96
CASES = ("return-1", "return-10", "return-100", "cart-10", "any-10", "any-100")
RENEW = ("return-10", "return-100")
BINS = (1, 2, 5, 10, 20, 50, 100, 200, 500, 1000)


def merge(bucket, item, price):
    if bucket.setdefault(item, price) != price:
        bucket[item] = 0


def enroll(store, panel):
    profiles, prices, _, _ = panel
    groups = {k: defaultdict(list) for k in CASES}
    stats = {
        k: Counter(eligible=0, missing=0, unclear=0, already=0, owners=0, watches=0)
        for k in CASES
    }
    for owner, items in profiles.items():
        draw, phase = p.assignment(store, owner)
        selected = set()
        for item, mask in items.items():
            views = mask & p.DAYS
            if not views or mask & p.PURCHASE:
                continue
            base = prices[views.bit_length() - 1][item]
            if not base:
                continue
            latest = prices[13].get(item)
            cap = base * 95 // 100
            for name in CASES:
                source, rate = name.split("-")
                if (
                    draw >= int(rate)
                    or source == "return"
                    and views.bit_count() < 2
                    or source == "cart"
                    and not mask & p.CART
                ):
                    continue
                row = stats[name]
                row["eligible"] += 1
                if latest is None:
                    row["missing"] += 1
                elif latest == 0:
                    row["unclear"] += 1
                elif latest <= cap:
                    row["already"] += 1
                else:
                    row["watches"] += 1
                    groups[name][item].append((owner, cap, phase))
                    selected.add(name)
        for name in selected:
            stats[name]["owners"] += 1
    return groups, stats


def publish(initial, slots, refresh):
    previous = initial.copy()
    issued = {}
    remaining = set()
    records = defaultdict(list)
    total = Counter(
        public=0, public_pack=0, known=0, known_pack=0, disagree=0, observed=0
    )
    for t, bucket in enumerate(slots):
        count = known = 0
        for item, price in bucket.items():
            if not price:
                total["disagree"] += 1
                continue
            total["observed"] += 1
            changed = previous.get(item) != price
            if changed:
                remaining.add(item)
            retry = refresh is True or (
                refresh in ("lower", "once")
                and price < initial.get(item, 0)
                and (refresh == "lower" or item in remaining)
            )
            if changed or retry and t - issued.get(item, -1) >= 4:
                if not changed:
                    remaining.discard(item)
                known += int(bool(initial.get(item)))
                records[item].append((t, price))
                issued[item] = t
                count += 1
            previous[item] = price
        total["known"] += known
        total["known_pack"] += p.batches(known)
        total["public"] += count
        total["public_pack"] += p.batches(count)
    return records, total


def tally(group, slots, records):
    # Private checks at enrollment and at most three further attempts per product.
    stats = Counter(
        distinct=len(group),
        with_event=0,
        individual=0,
        personal=0,
        unique=0,
        shared=0,
        split=0,
        instant=0,
        valid=0,
        confirmed=0,
        attempts=0,
        unobserved=0,
        late=0,
    )
    send = Counter()
    regions = Counter()
    personal = [Counter() for _ in slots]
    histogram = Counter()
    for item, users in group.items():
        series = records.get(item, ())
        if not series:
            continue
        stats["with_event"] += 1
        n = len(users)
        histogram[n] += len(series)
        active_regions = {phase for _, _, phase in users}
        for t, _ in series:
            send[t] += 1
            for region in active_regions:
                regions[t, region] += 1
        for owner, cap, phase in users:
            first = valid = confirmed = None
            attempts = 0
            last_check = -1
            for i, (t, price) in enumerate(series):
                personal[t][owner] += 1
                if price > cap:
                    continue
                if first is None:
                    first = t
                seen = t + (phase - t) % 8
                if (
                    seen >= len(slots)
                    or seen - t >= 4
                    or i + 1 < len(series)
                    and series[i + 1][0] <= seen
                ):
                    continue
                if valid is None:
                    valid = seen
                if confirmed is not None or attempts >= 3 or seen == last_check:
                    continue
                attempts += 1
                last_check = seen
                actual = slots[seen].get(item)
                if not actual:
                    stats["unobserved"] += 1
                elif actual <= cap:
                    confirmed = seen
            stats["instant"] += int(first is not None)
            stats["valid"] += int(valid is not None)
            stats["confirmed"] += int(confirmed is not None)
            stats["attempts"] += attempts
            stats["late"] += int(confirmed is not None and confirmed > first)
    stats["personal"] = sum(p.batches(v) for t in personal for v in t.values())
    stats["individual"] = sum(k * v for k, v in histogram.items())
    stats["unique"] = sum(send.values())
    stats["shared"] = sum(map(p.batches, send.values()))
    stats["split"] = sum(map(p.batches, regions.values()))
    return stats, histogram


def finalize(row, hist):
    vals = dict(row)
    vals["max"] = max(hist, default=0)
    vals["ranges"] = {
        str(low): [
            sum(c for n, c in hist.items() if low <= n < high),
            sum(c * n for n, c in hist.items() if low <= n < high),
        ]
        for low, high in zip(BINS, (*BINS[1:], 10**9), strict=True)
    }
    for limit in (10, 100):
        vals[f"at{limit}"] = sum(c * n for n, c in hist.items() if n >= limit)
    carts = row["watches"] + row["instant"]
    vals["carts"] = carts
    vals["asleep_carts"] = row["watches"] + row["attempts"]
    vals["cost"] = {
        k: messages + 3 * carts
        for k, messages in {
            "per_item": row["individual"],
            "direct": row["personal"],
            "shared": row["personal"] + row["shared"],
            "one_post": row["personal"] + row["public_pack"],
            "known_post": row["personal"] + row["known_pack"],
            "hosted": row["shared"],
        }.items()
    }
    return vals


def run_store(root, store):
    rel, digest, start, end = p.SOURCES[store]
    path = root / Path(rel).name
    with path.open("rb") as raw:
        p.require(hashlib.file_digest(raw, "sha256").hexdigest() == digest)
    starts = p.data_windows(start, end)
    lookup = {
        (d + timedelta(days=x)).isoformat(): (n, x)
        for n, d in enumerate(starts)
        for x in range(28)
    }
    panels = [p.new_panel() for _ in starts]
    slots = [[{} for _ in range(SLOTS)] for _ in starts]
    total = 0
    with gzip.open(path, "rt", newline="", encoding="utf8") as stream:
        reader = csv.reader(stream)
        p.require(next(reader) == p.HEADER.split(","))
        for stamp, event, sku, _, _, _, price, owner, _ in reader:
            total += 1
            key = lookup.get(stamp[:10])
            if key is None:
                continue
            w, d = key
            if d < 14:
                p.collect(panels[w], d, event, int(sku), int(owner), price)
            elif event == "view":
                t = (d - 14) * 96 + int(stamp[11:13]) * 4 + int(stamp[14:16]) // 15
                merge(slots[w][t], int(sku), p.cents(price))
    aggregate = defaultdict(Counter)
    histograms = defaultdict(Counter)
    for w, panel in enumerate(panels):
        groups, enrolled = enroll(store.partition("_")[0], panel)
        for refresh in (False, True, "lower", "once"):
            series, base = publish(panel[1][13], slots[w], refresh)
            for name in RENEW if refresh else CASES:
                key = (
                    name
                    + {False: "", True: "-renew", "lower": "-lower", "once": "-once"}[
                        refresh
                    ]
                )
                stats, hist = tally(groups[name], slots[w], series)
                for source in (base, enrolled[name], stats):
                    aggregate[key].update(source)
                histograms[key].update(hist)
    return {
        "sha256": digest,
        "rows": total,
        "cases": {k: finalize(row, histograms[k]) for k, row in aggregate.items()},
    }


def replay(root, workers=1):
    names = list(p.SOURCES)
    if workers == 1:
        data = [run_store(root, name) for name in names]
    else:
        with ProcessPoolExecutor(
            max_workers=min(3, workers), mp_context=get_context("fork")
        ) as pool:
            data = list(pool.map(run_store, [root] * len(names), names))
    return dict(zip(names, data, strict=True))


def verify(data):
    old = p.unpack()[0]
    p.require(set(data) == set(old))
    for store, record in data.items():
        prior = old[store]
        p.require(
            record["rows"] == prior["rows"] and record["sha256"] == prior["sha256"]
        )
        cases = record["cases"]
        p.require(
            set(cases)
            == set(CASES)
            | {f"{key}-{opt}" for key in RENEW for opt in ("renew", "lower", "once")}
        )
        for key, v in cases.items():
            base = "-".join(key.split("-")[:2])
            p.require(v["eligible"] == prior["cases"][base + "-14"]["enrolled"])
            p.require(
                all(
                    type(x) is int and x >= 0
                    for k, x in v.items()
                    if k not in ("ranges", "cost")
                )
            )
            p.require(
                v["eligible"]
                == sum(v[k] for k in ("missing", "already", "unclear", "watches"))
            )
            p.require(
                v["owners"] <= v["watches"]
                and v["with_event"] <= v["distinct"] <= v["watches"]
            )
            p.require(
                v["confirmed"]
                <= v["valid"]
                <= v["instant"]
                == cases[base]["instant"]
                <= v["watches"]
            )
            p.require(v["late"] <= v["confirmed"])
            p.require(
                v["confirmed"] + v["unobserved"] == v["attempts"] <= 3 * v["valid"]
            )
            p.require(v["carts"] == v["watches"] + v["instant"])
            p.require(v["asleep_carts"] == v["watches"] + v["attempts"])
            p.require(
                v["shared"] <= v["unique"] <= v["known"] <= v["public"] <= v["observed"]
            )
            p.require(v["shared"] <= v["known_pack"] <= v["public_pack"] <= v["public"])
            p.require(v["shared"] <= v["split"] <= v["personal"] <= v["individual"])
            p.require(set(v["ranges"]) == set(map(str, BINS)))
            for i, label in enumerate(("unique", "individual")):
                p.require(v[label] == sum(x[i] for x in v["ranges"].values()))
            for limit in (10, 100):
                p.require(
                    v[f"at{limit}"]
                    == sum(x[1] for low, x in v["ranges"].items() if int(low) >= limit)
                )
            for low, high in zip(BINS, (*BINS[1:], 10**9), strict=True):
                n, fan = v["ranges"][str(low)]
                p.require(0 <= low * n <= fan <= min(high - 1, v["max"]) * n)
            cost = v["cost"]
            p.require(cost["direct"] == v["personal"] + 3 * v["carts"])
            p.require(cost["per_item"] == v["individual"] + 3 * v["carts"])
            p.require(cost["shared"] == cost["direct"] + v["shared"])
            p.require(cost["hosted"] == v["shared"] + 3 * v["carts"])
            p.require(cost["one_post"] == cost["direct"] + v["public_pack"])
            p.require(cost["known_post"] == cost["direct"] + v["known_pack"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archives", type=Path)
    parser.add_argument("--workers", type=int, choices=(1, 2, 3), default=1)
    args = parser.parse_args()
    data = json.loads(OUT.read_bytes())
    verify(data)
    if args.archives:
        p.require(replay(args.archives, args.workers) == data)
    for name, store in data.items():
        print(
            name,
            {
                k: (v["personal"], v["shared"], v["confirmed"])
                for k, v in store["cases"].items()
            },
        )


if __name__ == "__main__":
    main()
