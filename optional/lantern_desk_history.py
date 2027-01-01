"""Anonymous product-second collisions and hypothetical seller hold pools."""

import argparse
import gzip
import json
import random
from bisect import bisect_left
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import date, timedelta
from itertools import groupby
from math import fsum
from multiprocessing import get_context
from pathlib import Path

from . import lantern_pledge_history as history

REPORT = history.REPORT.with_name("lantern-desk-history.json")
PLAN = history.PLAN.with_name("lantern-desk-history-plan.ko.md")
PIN = "6f16b82387fee1ca5576de48fb8d53349f56260d7dd2702b4c2b355289522cc0"
SIZES = (1, 2, 5, 10)
POOLS = (1, 5)
LIVES = (60, 600, 1800)
TRIALS = 16
MODES = ("now", "return", "cart")
MEASURES = ("issued", "reused", "denied", "expired", "occupied", "other", "hit", "both")


def require(ok):
    if not ok:
        raise ValueError("Inconsistent desk history")


def blank():
    return {
        "rows": 0,
        "drops": 0,
        "pairs": 0,
        "retained": 0,
        "prior": 0,
        "targets": 0,
        "sales": 0,
        "sizes": {m: Counter() for m in MODES},
        "alerts": {m: Counter() for m in MODES},
        "holds": {
            f"{k}-{d}": {m: [Counter() for _ in range(TRIALS)] for m in MODES}
            for k in POOLS
            for d in LIVES
        },
    }


def offer(rows, start, price, triggers, targets, sales):
    seen = {}
    excluded = set()
    later = defaultdict(list)
    left = bisect_left(rows, (start - 86400,))
    right = bisect_left(rows, (start + 3601,), lo=left)
    for t, kind, user, value in rows[left:right]:
        if t == start or (t < start and kind == 2):
            excluded.add(user)
        elif t < start and kind == 0:
            if user not in seen or seen[user][0] < t:
                seen[user] = (t, set())
            seen[user][1].add(value)
        elif t > start and triggers is not None:
            if kind == 2:
                sales[t].add(user)
            if t <= start + 1800:
                later[user].append((t, kind, value))
    prior = {
        u
        for u, (_, values) in seen.items()
        if u not in excluded and price * 100 <= history.one(values) * 95
    }
    if triggers is None:
        return len(prior)
    for u in prior:
        triggers["now"][start][u] = price
        events = later.get(u, ())
        sale = next((t for t, k, _ in events if k == 2), start + 1801)
        if sale <= start + 1800 and history.price_on(events, sale, {2}) == price:
            targets[sale, u] = price
        for mode, kinds in (("return", {0, 1}), ("cart", {1})):
            first = next((t for t, k, _ in events if k in kinds), start + 1801)
            if first < sale and history.price_on(events, first, kinds) == price:
                triggers[mode][first][u] = price
    return len(prior)


def pressure(counts, groups):
    for people in groups.values():
        n = len(people)
        counts["notices"] += n
        counts["groups"] += 1
        counts["peak"] = max(counts["peak"], n)
        for k in SIZES:
            counts[f"busy{k}"] += int(n > k)
            counts[f"excess{k}"] += max(0, n - k)


def simulate(ticks, requests, sales, targets, capacity, ttl):
    """Expire first, then process simultaneous purchases, then new requests."""
    active = {}
    hits = set()
    costs = Counter()
    for t in ticks:
        buyers = sales.get(t, ())
        own = 0
        for u, (start, price) in list(active.items()):
            if start + ttl <= t:
                costs["expired"] += 1
            elif u in buyers:
                own += 1
                if targets.get((t, u)) == price:
                    hits.add((t, u))
            else:
                continue
            costs["occupied"] += min(ttl, t - start)
            del active[u]
        if len(active) == capacity:
            costs["other"] += len(buyers) - own
        for u, price in requests.get(t, ()):
            if u in active:
                costs["reused"] += 1
            elif len(active) == capacity:
                costs["denied"] += 1
            else:
                costs["issued"] += 1
                active[u] = (t, price)
    costs["expired"] += len(active)
    costs["occupied"] += ttl * len(active)
    costs["hit"] = len(hits)
    return costs, hits


def pools(triggers, sales, targets, data, rng):
    data["targets"] += len(targets)
    data["sales"] += sum(map(len, sales.values()))
    if not triggers["now"]:
        return
    for m in MODES:
        pressure(data["alerts"][m], triggers[m])
        data["sizes"][m].update(str(len(g)) for g in triggers[m].values())
    orders = {
        m: {t: sorted(users.items()) for t, users in triggers[m].items()} for m in MODES
    }
    ticks = {m: sorted(set(sales) | set(orders[m])) for m in MODES}
    for n in range(TRIALS):
        for order in orders.values():
            for people in order.values():
                if len(people) > 1:
                    rng.shuffle(people)
        for k in POOLS:
            for d in LIVES:
                group = data["holds"][f"{k}-{d}"]
                for mode in MODES:
                    costs, users = simulate(
                        ticks[mode], orders[mode], sales, targets, k, d
                    )
                    if mode == "now":
                        baseline = users
                    costs["both"] = len(users & baseline)
                    group[mode][n].update(costs)


def measure(rows, first, last, data, rng):
    """One SKU. The account, SKU and exact times never leave this function."""
    rows.sort()
    triggers = {m: defaultdict(dict) for m in MODES}
    sales = defaultdict(set)
    targets = {}
    previous = None
    for t, events in groupby(rows, key=lambda r: r[0]):
        values = [v for _, k, _, v in events if k == 0]
        if not values:
            continue
        price = history.one(values)
        prior = previous
        previous = t, price
        if (
            not prior
            or t - prior[0] > 86400
            or not 0 < price <= prior[1] * 95 // 100
            or t + 3660 > last
        ):
            continue
        data["drops"] += 1
        eligible = t - first >= 86400
        count = offer(rows, t, price, triggers if eligible else None, targets, sales)
        data["pairs"] += count
        if eligible:
            data["retained"] += 1
            data["prior"] += count
    if targets or triggers["now"]:
        pools(triggers, sales, targets, data, rng)


def replay(job):
    root, key = job
    rel, pin, start, _ = history.old.src.SOURCES[key]
    path = root / Path(rel).name
    require(history.digest(path) == pin)
    by_product = defaultdict(list)
    initial = date.fromisoformat(start)
    offsets = {
        (initial + timedelta(days=i)).isoformat().encode(): 86400 * i
        for i in range(-1, 200)
    }
    data = blank()
    first = 10**12
    last = 0
    with gzip.open(path, "rb") as stream:
        require(next(stream).rstrip() == history.old.src.p.HEADER.encode())
        for raw in stream:
            data["rows"] += 1
            stamp, event, sku, rest = raw.split(b",", 3)
            if event not in history.TYPES:
                continue
            _, amount, user, _ = rest.rsplit(b",", 3)
            t = (
                offsets[stamp[:10]]
                + 3600 * int(stamp[11:13])
                + 60 * int(stamp[14:16])
                + int(stamp[17:19])
            )
            first = min(first, t)
            last = max(last, t)
            by_product[int(sku)].append(
                (t, history.TYPES[event], int(user), history.parse_price(amount))
            )
    rng = random.Random("desk-151-" + key)
    for rows in by_product.values():
        measure(rows, first, last, data, rng)
    return key, data


def collect(root, workers):
    with ProcessPoolExecutor(workers, mp_context=get_context("spawn")) as pool:
        parts = dict(pool.map(replay, [(root, k) for k in history.old.src.SOURCES]))
    return {"plan": history.digest(PLAN), "source": history.PIN, "parts": parts}


def verify_values(obj, names):
    require(type(obj) is dict or type(obj) is Counter)
    require(set(obj) <= set(names))
    require(all(type(n) is int and n >= 0 for n in obj.values()))


def verify_alerts(obj):
    verify_values(
        obj,
        [
            "notices",
            "groups",
            "peak",
            *(f"{name}{k}" for name in ("busy", "excess") for k in SIZES),
        ],
    )
    row = Counter(obj)
    n, g, p = row["notices"], row["groups"], row["peak"]
    require(
        (not n and not g and not p)
        or (1 <= g <= n and 1 <= p <= n - g + 1 and n <= g * p)
    )
    require(row["excess1"] == n - g)
    previous, old, over = 0, g, n
    for k in SIZES:
        busy, excess = row[f"busy{k}"], row[f"excess{k}"]
        require(
            (p > k) == bool(busy)
            and busy <= old
            and busy <= excess <= max(0, p - k) * busy
        )
        require((k - previous) * busy <= over - excess <= (k - previous) * old)
        previous, old, over = k, busy, excess
    return n


def verify_part(part, source):
    require(set(part) == set(blank()))
    verify_values(
        {k: v for k, v in part.items() if k not in ("alerts", "holds", "sizes")},
        blank(),
    )
    require(
        part["rows"] == source["rows"]
        and part["drops"] == source["drops"]
        and part["pairs"] == source["prior"]["pairs"]
    )
    require(part["retained"] <= part["drops"] and part["prior"] <= part["pairs"])
    require(
        part["targets"]
        <= min(
            part["prior"],
            part["sales"],
            source["prior"]["by_second"]["3600"].get("purchase", 0),
        )
    )
    require(set(part["alerts"]) == set(MODES))
    n = {m: verify_alerts(group) for m, group in part["alerts"].items()}
    require(n["now"] == part["prior"])
    require(set(part["sizes"]) == set(MODES))
    for m in MODES:
        histogram = part["sizes"][m]
        require(
            all(
                type(k) is str
                and str(int(k)) == k
                and 0 < int(k) <= n[m]
                and type(v) is int
                and v > 0
                for k, v in histogram.items()
            )
        )
        frequencies = {int(key): v for key, v in histogram.items()}
        counts = Counter(part["alerts"][m])
        require(sum(frequencies.values()) == counts["groups"])
        require(sum(k * v for k, v in frequencies.items()) == counts["notices"])
        require(max(frequencies, default=0) == counts["peak"])
        for cap in SIZES:
            require(
                sum(v for k, v in frequencies.items() if k > cap)
                == counts[f"busy{cap}"]
            )
            require(
                sum(max(0, k - cap) * v for k, v in frequencies.items())
                == counts[f"excess{cap}"]
            )
    for m in MODES:
        require(
            n[m] <= min(part["prior"], source["prior"]["windows"][m].get("starts", 0))
        )
    require(set(part["holds"]) == set(blank()["holds"]))
    for k in POOLS:
        for d in LIVES:
            rows = part["holds"][f"{k}-{d}"]
            require(
                set(rows) == set(MODES)
                and all(type(x) is list and len(x) == TRIALS for x in rows.values())
            )
            for mode in MODES:
                for i, raw in enumerate(rows[mode]):
                    verify_values(raw, MEASURES)
                    row = Counter(raw)
                    require(row["issued"] + row["denied"] + row["reused"] == n[mode])
                    if not n[mode]:
                        require(not any(row.values()))
                    consumed = row["issued"] - row["expired"]
                    require(
                        row["expired"] * d + consumed
                        <= row["occupied"]
                        <= row["issued"] * d - consumed
                    )
                    require(row["hit"] <= min(consumed, part["targets"]))
                    require(row["other"] + consumed <= part["sales"])
                    base = rows["now"][i].get("hit", 0)
                    require(
                        max(0, base + row["hit"] - part["targets"])
                        <= row["both"]
                        <= min(base, row["hit"])
                    )
                    if mode == "now":
                        require(row["both"] == row["hit"])


def verify(doc):
    source = history.load()
    require(set(doc) == {"source", "plan", "parts"})
    require(doc["source"] == history.PIN and doc["plan"] == history.digest(PLAN))
    require(set(doc["parts"]) == set(source["parts"]))
    for key, part in doc["parts"].items():
        verify_part(part, source["parts"][key])


def combine(doc, exclude=()):
    total = blank()
    for key, part in doc["parts"].items():
        if key in exclude:
            continue
        for field in total.keys() - {"alerts", "holds", "sizes"}:
            total[field] += part[field]
        for mode in MODES:
            total["sizes"][mode].update(part["sizes"][mode])
            row = total["alerts"][mode]
            peak = max(row["peak"], part["alerts"][mode].get("peak", 0))
            row.update(part["alerts"][mode])
            row["peak"] = peak
            for scenario, rows in total["holds"].items():
                for i, line in enumerate(rows[mode]):
                    line.update(part["holds"][scenario][mode][i])
    return total


def load():
    require(history.digest(REPORT) == PIN)
    doc = json.loads(REPORT.read_bytes())
    verify(doc)
    return doc


def summary(data, slots, seconds, mode):
    trials = data["holds"][f"{slots}-{seconds}"][mode]
    return {k: sum(trial[k] for trial in trials) / TRIALS for k in MEASURES}


def expected_excess(histogram, cap, rate):
    """Expected unmet requests for independent responses, using the small-rate grid."""
    require(cap in SIZES and rate in (0.01, 0.05, 0.10))
    terms = []
    for size, count in histogram.items():
        n = int(size)
        if n <= cap:
            continue
        probability = (1 - rate) ** n
        for k in range(1, n + 1):
            probability *= ((n - k + 1) / k) * (rate / (1 - rate))
            if k > cap:
                terms.append(count * probability * (k - cap))
    return fsum(terms)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--archives", type=Path)
    parser.add_argument("--workers", type=int, choices=range(1, 7), default=2)
    args = parser.parse_args()
    doc = load()
    if args.archives:
        fresh = collect(args.archives, args.workers)
        verify(fresh)
        require(fresh == doc)
    for exclude in ((), ("nov",)):
        totals = combine(doc, exclude)
        print("omitted", exclude, {k: v for k, v in totals.items() if type(v) is int})
        for mode in MODES:
            print(mode, dict(totals["alerts"][mode]))
        for rate in (0.01, 0.05, 0.10):
            print(
                "response",
                rate,
                {k: expected_excess(totals["sizes"]["now"], k, rate) for k in SIZES},
            )
        print("capacity seconds mode", *MEASURES)
        for k in POOLS:
            for d in LIVES:
                for mode in MODES:
                    print(k, d, mode, *summary(totals, k, d, mode).values())


if __name__ == "__main__":
    main()
