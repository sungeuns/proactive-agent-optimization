"""Observed overlap in retail views and cart events, with no inferred subscriptions."""

import argparse
import gzip
import json
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import date, timedelta
from multiprocessing import get_context
from pathlib import Path

from . import lantern_latch_pulse_gap_window_retail as retail

history = retail.history
SOURCES = retail.SOURCES
STEM = "lantern-latch-pulse-gap-window-audience"
PLAN = history.ROOT / "research" / f"{STEM}-plan.ko.md"
FILE = history.ROOT / "results/measured" / f"{STEM}.json"
PIN = "b0f37e7b5f50c49630e9eb5152461e656715bf14c4720325cdd37ef060fb0c70"
MINUTES = (5, 20, 45, 150, 1440, 10080)
MODES = ("view", "cart")
COHORTS = ("repeat", "first")


def require(condition):
    if not condition:
        raise ValueError("Inconsistent audience evidence")


def earliest(rows):
    """First UTC second per key. Do not manufacture a price from conflicting ties."""
    seen = {}
    for t, key, price in rows:
        prior = seen.get(key)
        if prior is None:
            seen[key] = t, price
        elif prior[0] == t and prior[1] != price:
            seen[key] = t, 0
    return [(t, key, price) for key, (t, price) in seen.items()]


def group(rows, horizon, hist, priced_hist):
    """Sorted records for one item. Count one key once per inclusive window."""
    i = interests = groups = 0
    n = len(rows)
    while i < n:
        t, key, price = rows[i]
        i += 1
        end = t + horizon
        groups += 1
        if i == n or rows[i][0] > end:
            interests += 1
            hist[1] += 1
            if price:
                priced_hist[1] += 1
            continue
        keys = {key: price}
        while i < n and rows[i][0] <= end:
            _, key, price = rows[i]
            keys[key] = price if keys.get(key, price) == price else 0
            i += 1
        interests += len(keys)
        hist[len(keys)] += 1
        prices = {}
        for price in keys.values():
            if price:
                prices[price] = prices.get(price, 0) + 1
        for size in prices.values():
            priced_hist[size] += 1
    return interests, groups


def rollup(hist):
    return {
        "groups": sum(hist.values()),
        "interests": sum(size * n for size, n in hist.items()),
        "shared": sum(size * n for size, n in hist.items() if size >= 2),
        "groups10": sum(n for size, n in hist.items() if size >= 10),
        "groups100": sum(n for size, n in hist.items() if size >= 100),
        "interests10": sum(size * n for size, n in hist.items() if size >= 10),
        "interests100": sum(size * n for size, n in hist.items() if size >= 100),
        "peak": max(hist, default=0),
    }


def summary(ranking, hist, priced_hist):
    ranked = sorted(ranking, reverse=True)
    top = ranked[: (len(ranked) + 99) // 100]
    result = rollup(hist)
    require(result["interests"] == sum(x for x, _, _ in ranked))
    require(result["groups"] == sum(g for _, g, _ in ranked))
    prices = rollup(priced_hist)
    return result | {
        "items": len(ranked),
        "top_items": len(top),
        "top_interests": sum(x for x, _, _ in top),
        "top_groups": sum(g for _, g, _ in top),
        "priced": prices["interests"],
        "priced_groups": prices["groups"],
        "priced_shared": prices["shared"],
        "priced_interests10": prices["interests10"],
        "priced_interests100": prices["interests100"],
    }


def series(products):
    profiles = {
        k: {m: ([], defaultdict(int), defaultdict(int)) for m in MINUTES}
        for k in COHORTS
    }
    rows = sum(map(len, products.values()))
    for sku, events in products.items():
        events.sort()
        for cohort, seq in (("repeat", events), ("first", earliest(events))):
            for m, (ranking, hist, priced_hist) in profiles[cohort].items():
                interests, groups = group(seq, m * 60, hist, priced_hist)
                ranking.append((interests, groups, -sku))
    return {"rows": rows} | {
        k: {str(m): summary(*v) for m, v in batches.items()}
        for k, batches in profiles.items()
    }


def replay(job):
    root, key = job
    rel, pin, start, _ = SOURCES[key]
    path = root / Path(rel).name
    require(history.digest(path) == pin)
    observations = {k.encode(): defaultdict(list) for k in MODES}
    start = date.fromisoformat(start)
    offsets = {
        (start + timedelta(days=i)).isoformat().encode(): i * 86400
        for i in range(-1, 200)
    }
    count = 0
    with gzip.open(path, "rb") as src:
        require(next(src).rstrip() == history.old.src.p.HEADER.encode())
        for raw in src:
            count += 1
            stamp, event, sku, rest = raw.split(b",", 3)
            if event not in observations:
                continue
            _, amount, user, _ = rest.rsplit(b",", 3)
            t = (
                offsets[stamp[:10]]
                + 3600 * int(stamp[11:13])
                + 60 * int(stamp[14:16])
                + int(stamp[17:19])
            )
            observations[event][int(sku)].append(
                (t, int(user), history.parse_price(amount) if amount else 0)
            )
    return key, {"rows": count} | {
        m: series(observations.pop(m.encode())) for m in MODES
    }


def collect(root, workers):
    with ProcessPoolExecutor(workers, mp_context=get_context("spawn")) as pool:
        parts = dict(pool.map(replay, [(root, k) for k in SOURCES]))
    return {
        "plan": history.digest(PLAN),
        "credit": "REES46 cosmetics 2019-10 to 2020-02 and electronics events. Observed interactions only.",
        "archives": {k: v[1] for k, v in SOURCES.items()},
        "parts": parts,
    }


def save(doc):
    with FILE.open("xb") as out:
        out.write((json.dumps(doc, sort_keys=True, indent=2) + "\n").encode())


def totals(doc, minutes=45, mode="view", first=False, selected=None):
    """Pool counts, keeping each file's own ranking and taking the maximum peak."""
    if selected is None:
        selected = tuple(SOURCES)
    require(type(minutes) is int and minutes in MINUTES and mode in MODES)
    require(type(first) is bool and selected and len(selected) == len(set(selected)))
    require(set(selected) <= set(SOURCES))
    result = defaultdict(int)
    cohort = "first" if first else "repeat"
    for name in selected:
        part = doc["parts"][name][mode]
        result["rows"] += part["rows"]
        for k, v in part[cohort][str(minutes)].items():
            result[k] = max(result[k], v) if k == "peak" else result[k] + v
    return dict(result)


def check(r, rows):
    require(set(r) == set(summary([], {}, {})))
    require(all(type(v) is int and v >= 0 for v in r.values()))
    n, g, shared = r["interests"], r["groups"], r["shared"]
    require(r["items"] <= g <= n <= rows)
    require(r["top_items"] == (r["items"] + 99) // 100)
    require(r["top_items"] <= r["top_groups"] <= r["top_interests"] <= n)
    require(
        r["items"] - r["top_items"] <= g - r["top_groups"] <= n - r["top_interests"]
    )
    require(r["top_interests"] * r["items"] >= n * r["top_items"])
    require(r["interests100"] <= r["interests10"] <= shared <= n)
    require(r["groups100"] <= r["groups10"] <= g - (n - shared))
    require(r["groups100"] * 100 <= r["interests100"] <= r["groups100"] * r["peak"])
    require(
        (r["groups10"] - r["groups100"]) * 10
        <= r["interests10"] - r["interests100"]
        <= (r["groups10"] - r["groups100"]) * 99
    )
    small = g - (n - shared) - r["groups10"]
    require(2 * small <= shared - r["interests10"] <= 9 * small)
    require(n <= g * r["peak"] and r["peak"] <= n)
    require(
        (r["peak"] >= 10) == bool(r["groups10"])
        and (r["peak"] >= 100) == bool(r["groups100"])
    )
    require(
        r["priced_interests100"]
        <= r["priced_interests10"]
        <= r["priced_shared"]
        <= r["priced"]
        <= n
    )
    require(r["priced_groups"] <= r["priced"])
    require(
        r["priced_shared"] <= shared
        and r["priced_interests10"] <= r["interests10"]
        and r["priced_interests100"] <= r["interests100"]
    )
    require(r["priced"] - r["priced_groups"] <= n - g)


def verify(doc):
    require(doc["plan"] == history.digest(PLAN))
    require(doc["archives"] == {k: v[1] for k, v in SOURCES.items()})
    require(set(doc["parts"]) == set(SOURCES))
    prior = retail.read()["parts"]
    for name, part in doc["parts"].items():
        require(set(part) == {"rows", *MODES} and part["rows"] == prior[name]["rows"])
        for mode in MODES:
            m = part[mode]
            require(set(m) == {"rows", *COHORTS})
            require(m["rows"] == prior[name]["series"][mode]["rows"])
            for cohort in COHORTS:
                require(set(m[cohort]) == set(map(str, MINUTES)))
                prev = m["rows"]
                for cut in map(str, MINUTES):
                    r = m[cohort][cut]
                    check(r, m["rows"])
                    require(r["items"] == m["repeat"]["45"]["items"])
                    require(r["groups"] <= prev)
                    prev = r["groups"]
                    require(m["first"][cut]["groups"] <= m["repeat"][cut]["groups"])
                    require(
                        m["first"]["45"]["interests"]
                        == m["first"][cut]["interests"]
                        <= m["repeat"][cut]["interests"]
                    )


def read():
    require(history.digest(FILE) == PIN)
    doc = json.loads(FILE.read_bytes())
    verify(doc)
    return doc


def main():
    parser = argparse.ArgumentParser()
    flags = parser.add_mutually_exclusive_group()
    flags.add_argument("--measure", action="store_true")
    flags.add_argument("--replay", action="store_true")
    parser.add_argument("--archives", type=Path)
    parser.add_argument("--workers", type=int, choices=(1, 2, 3), default=3)
    args = parser.parse_args()
    if args.measure or args.replay:
        if not args.archives:
            parser.error("Supply the six local pinned archives with --archives")
        if args.measure and FILE.exists():
            parser.error("Measurement already exists")
        measured = collect(args.archives, args.workers)
        verify(measured)
        if args.measure:
            save(measured)
        else:
            require(measured == read())
    doc = read()
    print(json.dumps({m: totals(doc, mode=m) for m in MODES}, sort_keys=True))


if __name__ == "__main__":
    main()
