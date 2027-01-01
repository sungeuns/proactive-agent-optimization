"""Replay public schedules against anonymous watch multiplicities, offline only."""

import argparse
import csv
import gzip
import hashlib
import json
from collections import Counter
from functools import cache
from pathlib import Path
from typing import NamedTuple

from optional import pool_interest as pool

RESULT = pool.REPORT.with_name("relaytime-history.json")
SAMPLES = {
    "nov10": ("cosmetics_november", 10),
    "nov100": ("cosmetics_november", 100),
    "oct10": ("cosmetics", 10),
}
H = 48
PRICE = 110000
THRESHOLD = 100000
FEE = 6000
LIMITS = (95000, 98000, 101000, 104000, 107000)
SIZES = (4, 64, 512)
CONTEXTS = ("common", "fee", "restricted", "single")
PIN = "c6c54ca2b2f4fa81ce946f6c4902bc56154380c6797505ddab9410083be1213b"


def require(value):
    if not value:
        raise ValueError("Inconsistent schedule replay")


def cohorts(directory, store):
    name, sha, start, _ = pool.SOURCES[store]
    path = directory / Path(name).name
    with path.open("rb") as source:
        require(hashlib.file_digest(source, "sha256").hexdigest() == sha)
    panel = pool.new_panel()
    with gzip.open(path, "rt", encoding="utf-8", newline="") as source:
        rows = csv.reader(source)
        require(next(rows) == pool.HEADER.split(","))
        for timestamp, event, product, _, _, _, price, owner, _ in rows:
            day = int(timestamp[8:10]) - 2
            if timestamp[:7] == start[:7] and 0 <= day < 14:
                pool.collect(panel, day, event, int(product), int(owner), price)
    counts = {10: Counter(), 100: Counter()}
    profiles, prices, *_ = panel
    for user, items in profiles.items():
        for product, mask in items.items():
            views = mask & pool.DAYS
            if (
                views.bit_count() >= 2
                and not mask & pool.PURCHASE
                and prices[views.bit_length() - 1][product]
            ):
                counts[100][product] += 1
                if pool.assignment("cosmetics", user)[0] < 10:
                    counts[10][product] += 1
    return {
        p: [list(pair) for pair in sorted(Counter(c.values()).items())]
        for p, c in counts.items()
    }


def raw(directory):
    nov = cohorts(directory, "cosmetics_november")
    oct_ = cohorts(directory, "cosmetics")
    return {"nov10": nov[10], "nov100": nov[100], "oct10": oct_[10]}


def details(hist, store, rate, row):
    require(row["sha256"] == pool.SOURCES[store][1])
    require(hist and all(type(x) is int and x > 0 for pair in hist for x in pair))
    require([n for n, _ in hist] == sorted({n for n, _ in hist}))
    data = {
        "product": sum(c for _, c in hist),
        "enrolled": sum(c * n for n, c in hist),
        "singleton": sum(c for n, c in hist if n == 1),
        "ten": sum(c * n for n, c in hist if n >= 10),
        "hundred": sum(c * n for n, c in hist if n >= 100),
    }
    require(all(row["cases"][f"return-{rate}-1"][k] == v for k, v in data.items()))
    return {**data, "max": hist[-1][0], "sha256": row["sha256"]}


EPOCH = 1800000000
INFO = {
    "store": "demo",
    "product": "p00000",
    "country": "KR",
    "revision": 1,
    "observedAt": EPOCH,
    "currency": "KRW",
    "price": str(PRICE),
    "fee": str(FEE),
    "threshold": str(THRESHOLD),
    "basis": "after",
    "reserve": 0,
}


class Offer(NamedTuple):
    key: int
    start: int
    end: int
    amount: int

    def raw(self):
        return [
            EPOCH + 3600 * self.start,
            EPOCH + 3600 * self.end,
            f"C{self.key:04d}",
            str(self.amount),
        ]


def draws(seed):
    digest = hashlib.sha256(seed.encode()).digest()
    return tuple(
        int.from_bytes(digest[pos : pos + 4], "big") for pos in range(0, 12, 4)
    )


def offers(group, n):
    out = []
    for k in range(1, n + 1):
        attempt = 0
        while True:
            a, b, c = draws(f"relay-c|{group}|{k}|{attempt}")
            start = a % 60 - 12
            end = start + 6 + b % 19
            if end > 0:
                break
            attempt += 1
        out.append(Offer(k, max(0, start), min(H, end), 2000 + (c % 17) * 1000))
    return out


def total(o, context):
    if context == o.key or (context == "restricted" and o.key % 2 == 0):
        return PRICE
    net = PRICE - o.amount
    return net + (0 if net >= THRESHOLD else (12000 if context == "fee" else FEE))


def minimum(active, context="common"):
    return min(active, key=lambda o: (total(o, context), -o.end, o.key), default=None)


def face(active):
    return min(active, key=lambda o: (-o.amount, -o.end, o.key), default=None)


def compile_hours(rows, second=False):
    """Scan each hour instead of relying on the product heap implementation."""
    runs = []
    for t in range(H):
        active = [o for o in rows if o.start <= t < o.end]
        winner = minimum(active)
        if second:
            winner = minimum(o for o in active if o != winner)
        if not winner or total(winner, "common") >= PRICE:
            continue
        if runs and runs[-1][2] == winner and runs[-1][1] == t:
            runs[-1][1] += 1
        else:
            runs.append([t, t + 1, winner])
    return runs


def slots(runs):
    return [
        [EPOCH + a * 3600, EPOCH + b * 3600, *o.raw()[2:], EPOCH + o.end * 3600]
        for a, b, o in runs
    ]


def length(rows, kind="offers", second=None):
    data = {"version": 1, "info": INFO, kind: rows}
    if second is not None:
        data["second"] = second
    return len(json.dumps(data, separators=(",", ":")).encode())


class Wire(NamedTuple):
    rows: int
    size: int


def raw_size(rows):
    return Wire(len(rows), length([o.raw() for o in rows]))


@cache
def catalog(group, n):
    rows = offers(group, n)
    runs = compile_hours(rows)
    planned = [None] * H
    for a, b, o in runs:
        planned[a:b] = [o] * (b - a)
    secondary = compile_hours(rows, True)
    paired = [[o] if o else [] for o in planned]
    for start, end, offer in secondary:
        for t in range(start, end):
            paired[t].append(offer)
    blocked = Counter(o.key for o in planned if o).most_common(1)[0][0]
    listed = [tuple(o for o in rows if o.start <= t < o.end) for t in range(H)]
    active = tuple(raw_size(batch) for batch in listed)
    live_face = tuple(face(batch) for batch in listed)
    headline = face(rows)
    pub = {
        "all": raw_size(rows),
        "schedule": Wire(len(runs), length(slots(runs), "slots")),
        "backup": Wire(
            len(runs) + len(secondary), length(slots(runs), "slots", slots(secondary))
        ),
        "headline": raw_size([headline]),
        "signup": active[0],
        "refresh": active,
        "activeFace": tuple(raw_size([o] if o else []) for o in live_face),
    }
    # Each entry specifies an hourly choice, the assumed cost model, and a feed.
    methods = {}
    for context in CONTEXTS:
        cost = blocked if context == "single" else context
        exact = tuple(minimum(batch, cost) for batch in listed)
        if context == "common":
            require(tuple(planned) == exact)
            options = {
                "all": (exact, context, "all"),
                "schedule": (planned, context, "schedule"),
                "smaller": (
                    planned,
                    context,
                    min(("all", "schedule"), key=lambda feed: pub[feed].size),
                ),
                "headline": (
                    tuple(headline if headline in batch else None for batch in listed),
                    context,
                    "headline",
                ),
                "signup": (
                    tuple(
                        minimum(o for o in batch if o.start == 0) for batch in listed
                    ),
                    context,
                    "signup",
                ),
                "refresh": (exact, context, "refresh"),
                "activeFace": (live_face, context, "activeFace"),
                "netOnly": (live_face, "net", "activeFace"),
            }
        else:
            options = {
                "all": (exact, cost, "all"),
                "backup": (
                    tuple(minimum(batch, cost) for batch in paired),
                    cost,
                    "backup",
                ),
                "blind": (planned, "common", "schedule"),
                "reprice": (planned, cost, "schedule"),
            }
        for name, (choice, model, feed) in options.items():
            scores = tuple(
                PRICE
                if o is None
                else PRICE - o.amount
                if model == "net"
                else total(o, model)
                for o in choice
            )
            actual = tuple(PRICE if o is None else total(o, cost) for o in choice)
            methods[context, name] = (scores, actual, pub[feed])
    return methods


@cache
def permitted(phase, opening):
    return tuple(t for t in range(phase, H, 3) if (t - opening) % 24 < 14)


def watches(sample, hist):
    i = 0
    for m, count in hist:
        for _ in range(count):
            group = draws(f"relay-g|{sample}|{i}")[0] % 32
            users = []
            for j in range(m):
                a, b, c = draws(f"relay-w|{sample}|{i}|{j}")
                users.append((permitted(a % 3, b % 24), LIMITS[c % len(LIMITS)]))
            yield group, users
            i += 1


def simulate(hist, sample, n):
    stats = {context: {} for context in CONTEXTS}
    for group, users in watches(sample, hist):
        targets = {}
        for (context, name), (scores, actual, wire) in catalog(group, n).items():
            row = stats[context].get(name)
            if not row:
                row = stats[context][name] = {
                    "private": 0,
                    "rejected": 0,
                    "first": 0,
                    "late": 0,
                    "miss": 0,
                    "shared": 0,
                    "rows": 0,
                    "bytes": 0,
                    "separate": 0,
                    "separateRows": 0,
                    "separateBytes": 0,
                }
            changing = not isinstance(wire, Wire)
            asked = set()
            hits = []
            requests = entries = size = 0
            for times, cap in users:
                hit = None
                for t in times:
                    if changing:
                        asked.add(t)
                        requests += 1
                        entries += wire[t].rows
                        size += wire[t].size
                    if scores[t] <= cap:
                        row["private"] += 1
                        if actual[t] <= cap:
                            hit = t
                        else:
                            row["rejected"] += 1
                        break
                hits.append(hit)
            if name == "all":
                targets[context] = hits
            for got, ref in zip(hits, targets[context], strict=True):
                if got is not None:
                    require(ref is not None and got >= ref)
                    row["first" if got == ref else "late"] += 1
                elif ref is not None:
                    row["miss"] += 1
            if changing:
                batch = [wire[t] for t in asked]
                row["shared"] += len(batch)
                row["rows"] += sum(b.rows for b in batch)
                row["bytes"] += sum(b.size for b in batch)
                row["separate"] += requests
                row["separateRows"] += entries
                row["separateBytes"] += size
            else:
                row["shared"] += 1
                row["rows"] += wire.rows
                row["bytes"] += wire.size
                row["separate"] += len(users)
                row["separateRows"] += wire.rows * len(users)
                row["separateBytes"] += wire.size * len(users)
    for context, methods in stats.items():
        for name, row in methods.items():
            require(row["first"] + row["late"] == row["private"] - row["rejected"])
            require(row["first"] + row["late"] + row["miss"] == methods["all"]["first"])
            require(
                row["shared"] <= row["separate"]
                and row["bytes"] <= row["separateBytes"]
            )
            if (context == "common" and name in ("schedule", "refresh", "smaller")) or (
                context == "single" and name == "backup"
            ):
                require(row["first"] == methods["all"]["first"] and not row["rejected"])
    return stats


def report(hist):
    require(
        hashlib.sha256(json.dumps(hist, sort_keys=True).encode()).hexdigest() == PIN
    )
    registry, _ = pool.unpack()
    require(set(hist) == set(SAMPLES))
    return {
        "histograms": hist,
        "samples": {
            k: {
                "input": details(hist[k], store, p, registry[store]),
                "density": {str(n): simulate(hist[k], k, n) for n in SIZES},
            }
            for k, (store, p) in SAMPLES.items()
        },
    }


def canonical(x):
    return (json.dumps(x, sort_keys=True, indent=2) + "\n").encode()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archives", type=Path)
    parser.add_argument("--record", action="store_true")
    args = parser.parse_args()
    if args.record and not args.archives:
        parser.error("--record requires --archives")
    hist = (
        raw(args.archives)
        if args.archives
        else json.loads(RESULT.read_bytes())["histograms"]
    )
    outcome = report(hist)
    if args.record:
        RESULT.write_bytes(canonical(outcome))
    require(RESULT.read_bytes() == canonical(outcome))
    for key, cases in outcome["samples"].items():
        print(
            key, cases["input"]["enrolled"], cases["density"]["4"]["common"]["schedule"]
        )
