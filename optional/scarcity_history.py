"""Anonymous product-level replay of hypothetical simultaneous notification ceilings."""

import argparse
import gzip
import hashlib
import json
import math
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from datetime import timedelta
from functools import lru_cache
from multiprocessing import get_context
from pathlib import Path

from optional import next_interest as prior

REPORT = prior.OUT.with_name("scarcity-history.json")
DIGESTS = {
    "stream-interest": "f414c64b62338d0316424d31029fb5130f073fe269157301529df719b7e422a0",
    "next-interest": "08b0f9694b131cc387c167d79bbfdd3413272815d95a0bc8c123d53009579411",
    "pool-interest-peak": "81a862b45641cb1ad6fa4a7984629b862979cc790fe265ad73c1d3b0d2a49572",
}
PRODUCT_DIGEST = "a8f7b78f800d9ecac23ee080a690c532675ac297c66c37d7dfa80857e67b6bb9"
LIMITS = (1, 5, 20)
PCT = (1, 10, 100)
COLUMNS = ("events_over", "excess", "excess_after_four", "excess_without_next_purchase")
MODES = ("clean", "daily", "all")
SLOTS = 14 * 96


def check(value):
    if not value:
        raise ValueError("Invalid simultaneous demand aggregate")


def source(key):
    raw = REPORT.with_name(key + ".json").read_bytes()
    check(hashlib.sha256(raw).hexdigest() == DIGESTS[key])
    return json.loads(raw)


def observations(archive):
    # Never decode, parse or retain the two trailing user and session columns.
    # These pinned CSVs have plain timestamps, event names, numeric items and prices.
    with gzip.open(archive, "rb") as src:
        check(next(src).rstrip() == prior.p.HEADER.encode())
        for raw in src:
            public = raw.rsplit(b",", 2)[0]
            stamp, event, sku, rest = public.split(b",", 3)
            yield stamp, event, int(sku), rest.rsplit(b",", 1)[1]


class Panel:
    def __init__(self):
        self.initial = {}
        self.before = Counter()
        self.exclude = set()
        self.prices = [{} for _ in range(SLOTS)]
        self.orders = Counter()

    def put(self, day, slot, item, event, value):
        if day < 14:
            if event == b"view" and day == 13:
                prior.merge(self.initial, item, prior.p.cents(value.decode()))
            if event == b"cart":
                self.before[item, slot] += 1
            elif event in (b"purchase", b"remove_from_cart"):
                self.exclude.add((item, slot))
        elif event == b"view":
            prior.merge(self.prices[slot], item, prior.p.cents(value.decode()))
        elif event == b"purchase":
            self.orders[item, slot, prior.p.cents(value.decode())] += 1

    def counts(self):
        adds = Counter()
        clean = Counter()
        dates = Counter()
        for (item, slot), n in self.before.items():
            adds[item] += n
            if (item, slot) not in self.exclude:
                clean[item] += 1
                dates[item] |= 1 << (slot // 96)
        return {
            item: (clean[item] if days >= 2 else 0, days if days >= 2 else 0, n)
            for item, n in adds.items()
            for days in (dates[item].bit_count(),)
        }

    def first(self):
        picked = set()
        for t, prices in enumerate(self.prices):
            for item, value in prices.items():
                ref = self.initial.get(item)
                if not ref or not value or item in picked or value * 100 > ref * 95:
                    continue
                picked.add(item)
                adjacent = t > 0 and self.prices[t - 1].get(item, 0) * 100 > ref * 95
                rounds = 1
                while (
                    rounds < 4
                    and t + rounds < SLOTS
                    and self.prices[t + rounds].get(item) == value
                ):
                    rounds += 1
                purchases = None
                if t + 4 < SLOTS:
                    purchases = sum(
                        self.orders[item, j, value] for j in range(t + 1, t + 5)
                    )
                yield item, t, rounds, adjacent, purchases


def sample(root, name):
    rel, digest, *_ = prior.SOURCES[name]
    archive = root / Path(rel).name
    with archive.open("rb") as src:
        check(hashlib.file_digest(src, "sha256").hexdigest() == digest)
    starts = prior.starts(name)
    index = {
        (day + timedelta(days=d)).isoformat().encode(): (i, d)
        for i, day in enumerate(starts)
        for d in range(28)
    }
    panels = [Panel() for _ in starts]
    count = 0
    for stamp, event, item, price in observations(archive):
        count += 1
        group = index.get(stamp[:10])
        if group is None:
            continue
        i, day = group
        slot = (day % 14) * 96 + int(stamp[11:13]) * 4 + int(stamp[14:16]) // 15
        panels[i].put(day, slot, item, event, price)
    audit = Counter(known=0, rows=count, observed=0, conflict=0, drops=0)
    events = {mode: [] for mode in MODES}
    enrolled = Counter()
    for i, panel in enumerate(panels):
        audit["known"] += sum(bool(v) for v in panel.initial.values())
        for slot in panel.prices:
            for item, value in slot.items():
                if panel.initial.get(item):
                    audit["observed" if value else "conflict"] += 1
        counts = panel.counts()
        for item, weights in counts.items():
            if panel.initial.get(item):
                for mode, n in zip(MODES, weights, strict=True):
                    enrolled[mode] += n
        for item, t, rounds, adjacent, purchases in panel.first():
            audit["drops"] += 1
            for mode, n in zip(MODES, counts.get(item, (0, 0, 0)), strict=True):
                if n:
                    events[mode].append((n, i * SLOTS + t, rounds, adjacent, purchases))
    return {
        "sha256": digest,
        "audit": dict(audit),
        "adjacent_only": summarize(
            [r for r in events["clean"] if r[3]], enrolled["clean"]
        ),
        "modes": {mode: summarize(events[mode], enrolled[mode]) for mode in MODES},
    }


@lru_cache(None)
def overflow(n, pct, b):
    """Expected over-budget mass and its probability for a Binomial(n,p) draw."""
    check(n >= 0 and pct in PCT and b > 0)
    if n <= b:
        return 0.0, 0.0
    if pct == 100:
        return 1.0, float(n - b)
    p = pct / 100
    # Only probabilities through b are needed. Avoid huge combinatorial factors.
    terms = []
    logp = n * math.log1p(-p)
    for j in range(b + 1):
        terms.append(math.exp(logp))
        logp += math.log((n - j) * p / ((j + 1) * (1 - p)))
    q = max(0.0, 1 - math.fsum(terms))
    excess = max(0.0, n * p - b + math.fsum((b - j) * v for j, v in enumerate(terms)))
    return q, excess


def summarize(events, enrolled):
    slots = Counter()
    for n, t, *_ in events:
        slots[t] += n
    table = {}
    for pct in PCT:
        row = {}
        for b in LIMITS:
            totals = [0.0] * len(COLUMNS)
            for n, _, steps, _, sales in events:
                over, blocked = overflow(n, pct, b)
                totals[0] += over
                totals[1] += blocked
                totals[2] += overflow(n, pct, b * steps)[1]
                if sales == 0:
                    totals[3] += blocked
            row[str(b)] = [round(x, 6) for x in totals]
        table[str(pct)] = row
    return {
        "enrolled": enrolled,
        "events": len(events),
        "signals": sum(slots.values()),
        "max_product": max((r[0] for r in events), default=0),
        "max_slot": max(slots.values(), default=0),
        "top_ten": sum(sorted((r[0] for r in events), reverse=True)[:10]),
        "adjacent": sum(r[0] for r in events if r[3]),
        "continuous": [sum(r[0] for r in events if r[2] == i) for i in range(1, 5)],
        "full_hour": sum(r[4] is not None for r in events),
        "purchase_events": sum(bool(r[4]) for r in events),
        "purchase_lines": sum(r[4] or 0 for r in events),
        "uptake": table,
    }


def daily_bounds(total, items, largest, b):
    """Sharp extremes when product counts are positive and one equals largest."""
    if not items:
        check(total == largest == 0)
        return 0, 0
    check(1 <= largest and largest + items - 1 <= total <= items * largest)
    if largest <= b:
        return 0, 0
    full, rest = divmod(total - items, largest - 1)
    return max(largest - b, total - b * items), full * (largest - b) + max(
        0, rest + 1 - b
    )


def bounds(row):
    # Each product that crosses any 5/10/20/30% tier crosses 5% once.
    # Every extra tier message goes to at least one pre-enrolled watch.
    hits = row["d5_hit"]
    messages = row["tiers_rows"]
    deliveries = row["tiers_individual"]
    check(hits <= deliveries <= 4 * hits)
    low = max((messages + 3) // 4, messages - (deliveries - hits))
    high = min(messages, hits)
    check(low <= high)
    return {
        "signals": hits,
        "products": [low, high],
        "excess": {
            str(b): [max(0, hits - high * b), max(0, hits - low + 1 - b)]
            for b in LIMITS
        },
    }


def daily(sample):
    counts = Counter()
    limits = {str(b): [0, 0] for b in LIMITS}
    for block in sample.values():
        for total, items, largest in zip(
            block["first"], block["items"], block["largest"], strict=True
        ):
            counts["signals"] += total
            counts["events"] += items
            counts["peak"] = max(largest, counts["peak"])
            for b in LIMITS:
                l, h = daily_bounds(total, items, largest, b)
                limits[str(b)][0] += l
                limits[str(b)][1] += h
    return dict(counts) | {"excess": limits}


def tighten(repeat, raw, streams):
    # Each first drop is one of all recorded price changes. Stream excludes
    # some already-affordable watches. Each can add at most one excess.
    for key, name in (
        ("cosmetics", "oct"),
        ("cosmetics_november", "nov"),
        ("electronics", "electronics"),
    ):
        check(streams[key]["sha256"] == raw[name]["sha256"])
        for label, row in repeat[name].items():
            group = "return-10" if label == "last-10" else label
            stream = streams[key]["cases"][group]
            omitted = stream["already"]
            check(stream["watches"] + omitted == raw[name]["groups"][group]["watches"])
            for b in LIMITS:
                check(str(b) in stream["ranges"])
                upper = omitted + sum(
                    h - b * k
                    for level, (k, h) in stream["ranges"].items()
                    if int(level) >= b
                )
                pair = row["excess"][str(b)]
                pair[1] = min(pair[1], upper)
                check(pair[0] <= pair[1])


def report(products):
    raw = source("next-interest")
    repeat = {
        name: {tier: bounds(row) for tier, row in values["groups"].items()}
        for name, values in raw.items()
    }
    tighten(repeat, raw, source("stream-interest"))
    return {
        "columns": list(COLUMNS),
        "inputs": DIGESTS,
        "products": products,
        "repeat": repeat,
        "daily_10": {
            key: daily(sample) for key, sample in source("pool-interest-peak").items()
        },
    }


def verify(data):
    products = data["products"]
    raw = source("next-interest")
    check(set(products) == set(raw))
    for name, r in products.items():
        baseline = raw[name]
        a = r["audit"]
        check(a["rows"] == baseline["rows"] and r["sha256"] == baseline["sha256"])
        for k in ("known", "observed", "conflict"):
            check(a[k] == baseline["public"][k])
        check(a["drops"] <= a["known"])
        check(set(r["modes"]) == set(MODES))
        levels = r["modes"]
        for k in ("signals", "enrolled", "max_product", "max_slot"):
            check(levels["daily"][k] <= levels["clean"][k] <= levels["all"][k])
        restricted = r["adjacent_only"]
        check(
            restricted["signals"]
            == levels["clean"]["adjacent"]
            == restricted["adjacent"]
        )
        check(restricted["events"] <= levels["clean"]["events"])
        for row in (*levels.values(), restricted):
            n = row["signals"]
            check(n == sum(row["continuous"]) <= row["enrolled"])
            check(0 <= row["max_product"] <= row["max_slot"] <= n)
            check(0 <= row["max_product"] <= row["top_ten"] <= n)
            check(
                0
                <= row["purchase_events"]
                <= row["full_hour"]
                <= row["events"]
                <= a["drops"]
            )
            check(
                0 <= row["adjacent"] <= n
                and row["purchase_events"] <= row["purchase_lines"]
            )
            for pct in PCT:
                last = n * pct / 100
                for b in LIMITS:
                    events, extra, remain, absent = row["uptake"][str(pct)][str(b)]
                    check(0 <= events <= row["events"] and events <= extra + 1e-5)
                    check(0 <= remain <= extra <= last + 1e-5 and 0 <= absent <= extra)
                    last = extra
            check(row["uptake"]["100"]["1"][1] == n - row["events"])
    exact = json.dumps(products, sort_keys=True, separators=(",", ":")).encode()
    check(hashlib.sha256(exact).hexdigest() == PRODUCT_DIGEST)
    check(data == report(products))


def replay(root, workers):
    names = list(prior.SOURCES)
    if workers == 1:
        results = [sample(root, n) for n in names]
    else:
        with ProcessPoolExecutor(
            max_workers=workers, mp_context=get_context("spawn")
        ) as pool:
            results = list(pool.map(sample, [root] * len(names), names))
    return report(dict(zip(names, results, strict=True)))


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--archives", type=Path)
    cli.add_argument("--workers", type=int, choices=(1, 2, 3), default=1)
    cli.add_argument("--write", action="store_true")
    args = cli.parse_args()
    if args.write and not args.archives:
        cli.error("--write needs --archives")
    d = (
        replay(args.archives, args.workers)
        if args.archives
        else json.loads(REPORT.read_bytes())
    )
    verify(d)
    raw = (json.dumps(d, indent=2, sort_keys=True) + "\n").encode()
    if args.write:
        REPORT.write_bytes(raw)
    check(REPORT.read_bytes() == raw)
    print("Verified per-product notification budgets.")


if __name__ == "__main__":
    main()
