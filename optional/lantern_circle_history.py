"""Shared-host fan-out and private confirmation queues in a first-view replay."""

import argparse
import json
from bisect import bisect_right
from collections import Counter, defaultdict
from itertools import groupby
from pathlib import Path
from typing import NamedTuple
from unittest.mock import patch

from . import lantern_sparse_history as sparse

f = sparse.f
MONTHS = sparse.history.MONTHS
PLAN = sparse.PLAN.with_name("lantern-circle-history-plan.ko.md")
OUT = sparse.OUT.with_name("lantern-circle-history.json")
PIN = "4eb1ea33e209fcf999aa079eb5c8bafe49d57a5ab1a9618f90c9ace4c8030d4d"
STEP = sparse.STEP
ARMS = ("ids", "stamps", "prices")
RATES = (10, 30, 100, 300, 1000, 3000)
TTLS = (300, 1800)
ORDERS = ("mixed", "oldest")
KEYS = [(r, w, p) for r in RATES for w in TTLS for p in ORDERS]
BURSTS = [(r, h) for r in RATES[:4] for h in (1, 6, 72, 288)]
PEAK = 3000
FIELDS = (
    "events",
    "watches",
    "opportunities",
    "published",
    "slots",
    "first",
    "fast",
    "returned",
)
COST = ("items", "accounts", "multi", "winners")
METRICS = (
    "served",
    "overflow",
    "carried",
    "dropped",
    "stale",
    "hits",
    "fast",
    "returned",
)


def require(ok):
    if not ok:
        raise ValueError("Inconsistent shared-host capacity replay")


def name(rate, ttl, order):
    return f"{rate}/{ttl}/{order}"


class Target(NamedTuple):
    begin: int
    end: int
    returned: bool


class Job(NamedTuple):
    tick: int
    user: int
    oldest: int
    targets: tuple[Target, ...]


def order_key(job, policy):
    # Deterministic 32-bit permutation as in the previous device replay.
    return (
        job.tick,
        job.oldest if policy == "oldest" else 0,
        (2654435761 * job.user) & 0xFFFFFFFF,
        job.user,
    )


def simulate(ordered, rate, ttl):
    """FIFO from earliest tick, latest completion inclusive. Time multiplied by rate."""
    require(rate > 0 and ttl > 0)
    r = Counter(dict.fromkeys(METRICS, 0))
    free = 0
    for tick, _, _, targets in ordered:
        now = tick * rate
        completion = max(now, free) + STEP
        if completion > now + ttl * rate:
            r["overflow"] += 1
            r["dropped"] += len(targets)
            continue
        free = completion
        r["served"] += 1
        r["carried"] += completion > now + STEP * rate
        for begin, end, returned in targets:
            if completion >= end * rate:
                r["stale"] += 1
                continue
            r["hits"] += 1
            r["fast"] += completion < (begin + 60) * rate
            r["returned"] += returned
    return r


def burst(ordered, refill, horizon):
    """Reserve at most the accrued credit. No borrowing or deferred jobs."""
    require(refill > 0 and horizon > 0)
    available = last = 0
    accepted = []
    overflow = dropped = spikes = high = 0
    for tick, rows in groupby(ordered, key=lambda job: job.tick):
        require(tick > last and tick % STEP == 0)
        available = min(horizon * refill, available + ((tick - last) // STEP) * refill)
        group = list(rows)
        used = min(available, PEAK, len(group))
        accepted.extend(group[:used])
        overflow += len(group) - used
        dropped += sum(len(job.targets) for job in group[used:])
        spikes += used > refill
        high = max(high, used)
        last = tick
        available -= used
    r = simulate(accepted, PEAK, STEP)
    require(not r["overflow"])
    r.update(overflow=overflow, dropped=dropped, spikes=spikes, high=high)
    return r


def dist(values):
    return dict(Counter(map(str, values)))


class Pool:
    """Group only same-account work at the same public snapshot boundary."""

    def __init__(self):
        self.pending = defaultdict(list)
        self.fan = []

    def add(self, tick, user, start, target):
        self.pending[tick, user].append((start, target))

    def jobs(self):
        return [
            Job(
                tick,
                user,
                min(t for t, _ in group),
                tuple(target for _, target in group if target is not None),
            )
            for (tick, user), group in self.pending.items()
        ]

    def finish(self, n):
        jobs = self.jobs()
        slots = Counter(row.tick for row in jobs)
        c = Counter(
            items=sum(self.fan),
            accounts=len(jobs),
            multi=sum(len(group) > 1 for group in self.pending.values()),
            winners=sum(len(job.targets) for job in jobs),
        )
        queue = {}
        rollover = {}
        for order in ORDERS:
            ordered = sorted(jobs, key=lambda job: order_key(job, order))
            if order == "mixed":
                for refill, horizon in BURSTS:
                    rollover[f"{refill}/{horizon}"] = burst(ordered, refill, horizon)
            for rate in RATES:
                for ttl in TTLS:
                    queue[name(rate, ttl, order)] = simulate(ordered, rate, ttl)
        return {
            "counts": c,
            "products": dist(self.fan),
            "slots": dist(slots[t * STEP] for t in range(1, n + 1)),
            "queue": queue,
            "rollover": rollover,
        }


class Replay:
    def __init__(self):
        self.c = Counter(dict.fromkeys(FIELDS, 0))
        self.pools = {k: Pool() for k in ARMS}

    def product(self, rows, last, unused, seed):
        self.c["slots"] = last // STEP
        entries = {}
        timeline = {}
        changes = []
        rows.sort()
        for t, events in groupby(rows, key=lambda x: x[0]):
            samples = []
            for _, kind, user, price in events:
                if not kind:
                    samples.append(price)
                    if user not in entries:
                        entries[user] = [t, bool(price), t + f.DAY, False]
                        continue
                if user not in entries:
                    continue
                info = entries[user]
                if t == info[0]:
                    if kind:
                        info[3] = True
                    elif price:
                        info[1] = True
                elif t < info[2]:
                    info[2] = t
            if samples:
                timeline[t] = p = f.history.one(samples)
                if not changes or changes[-1][1] != p:
                    changes.append((t, p, False))
        final = {}
        for stamp, price, _ in changes[1:]:
            edge = ((stamp + STEP - 1) // STEP) * STEP
            if 0 < edge <= last:
                final[edge] = stamp, price
        edges = list(final)
        times = [row[0] for row in changes]
        self.c["published"] += len(final)
        fans = [Counter() for _ in ARMS]
        for user, (start, known, stop, tied) in entries.items():
            if start + f.DAY > last or tied or not known or not timeline[start]:
                continue
            self.c["watches"] += 1
            if not edges and times[-1] <= start:
                continue
            limit = 95 * timeline[start] // 100
            window = f.opportunity(
                changes[bisect_right(times, start) : bisect_right(times, stop - 1)],
                limit,
                stop,
            )
            if window:
                self.c["opportunities"] += 1
            for j in range(bisect_right(edges, start), bisect_right(edges, stop - 1)):
                tick = edges[j]
                stamp, p = final[tick]
                matched = 0 < p <= limit
                require(not matched or (stamp > start and window is not None))
                target = None
                if matched and window[0] <= tick < window[1]:
                    target = Target(*window, stop < start + f.DAY)
                    self.c["first"] += 1
                    self.c["fast"] += tick - target.begin < 60
                    self.c["returned"] += target.returned
                for index, keep in enumerate((True, stamp > start, matched)):
                    if keep:
                        self.pools[ARMS[index]].add(tick, user, start, target)
                        fans[index][tick] += 1
                if matched:
                    break
        for arm, fan in zip(ARMS, fans, strict=True):
            self.pools[arm].fan.extend(fan[t] for t in edges)

    def finish(self, events):
        self.c["events"] = events
        return {
            "counts": self.c,
            **{k: pool.finish(self.c["slots"]) for k, pool in self.pools.items()},
        }


def replay(root, key):
    r = Replay()
    with patch.object(f, "product", r.product):
        _, data = f.replay((root, key))
    return r.finish(data["coverage"]["rows"])


def collect(root):
    return {
        "source": sparse.PIN,
        "plan": f.history.digest(PLAN),
        "parts": {k: replay(root, k) for k in MONTHS},
    }


def counts(c, keys):
    require(type(c) in (dict, Counter) and set(c) == set(keys))
    require(all(type(v) is int and v >= 0 for v in c.values()))


def hist(h, size, total):
    require(
        type(h) is dict
        and all(
            type(k) is str and k.isascii() and k.isdecimal() and k == str(int(k))
            for k in h
        )
    )
    require(all(type(v) is int and v > 0 for v in h.values()))
    require(sum(h.values()) == size and sum(int(k) * v for k, v in h.items()) == total)


def verify(doc):
    require(type(doc) is dict and set(doc) == {"source", "plan", "parts"})
    require(doc["source"] == sparse.PIN and doc["plan"] == f.history.digest(PLAN))
    require(type(doc["parts"]) is dict and set(doc["parts"]) == set(MONTHS))
    prev = sparse.load()["parts"]
    for key, part in doc["parts"].items():
        require(type(part) is dict and set(part) == {"counts", *ARMS})
        meta = part["counts"]
        counts(meta, FIELDS)
        old = prev[key]["counts"]
        for field in FIELDS:
            require(
                meta[field]
                == old[
                    {
                        "slots": "active_slots",
                        "fast": "under60",
                        "returned": "before_return_first",
                    }.get(field, field)
                ]
            )
        for arm, items, batch in (
            ("ids", old["selected_items"], "selected_batches"),
            ("stamps", old["selected_items"] - old["unnecessary"], "stamp_batches"),
            ("prices", old["price_reads"], "distinct_reads"),
        ):
            data = part[arm]
            require(
                type(data) is dict
                and set(data) == {"counts", "products", "slots", "queue", "rollover"}
            )
            c = data["counts"]
            counts(c, COST)
            require(
                c["items"] == items
                and c["accounts"] == old[batch]
                and c["winners"] == meta["first"]
            )
            require(c["multi"] <= min(items - c["accounts"], c["accounts"]))
            hist(data["products"], meta["published"], items)
            hist(data["slots"], meta["slots"], c["accounts"])
            queue = data["queue"]
            require(type(queue) is dict and set(queue) == {name(*k) for k in KEYS})
            for rate, ttl, order in KEYS:
                q = queue[name(rate, ttl, order)]
                counts(q, METRICS)
                require(q["served"] + q["overflow"] == c["accounts"])
                require(q["hits"] + q["stale"] + q["dropped"] == c["winners"])
                require(q["carried"] <= q["served"])
                require(q["fast"] <= min(q["hits"], meta["fast"]))
                require(q["returned"] <= min(q["hits"], meta["returned"]))
                require(
                    (q["overflow"] > 0 or q["dropped"] == 0)
                    and (q["served"] > 0 or q["hits"] + q["stale"] == 0)
                )
                require(q["dropped"] <= q["overflow"] + items - c["accounts"])
                if ttl == STEP:
                    require(
                        q["carried"] == 0
                        and q["overflow"]
                        == sum(
                            max(0, int(n) - rate) * size
                            for n, size in data["slots"].items()
                        )
                    )
                if arm == "prices" and items == c["winners"]:
                    require(q["dropped"] >= q["overflow"])
                for field in ("served", "overflow", "carried"):
                    require(q[field] == queue[name(rate, ttl, "mixed")][field])
            bursts = data["rollover"]
            require(
                type(bursts) is dict and set(bursts) == {f"{r}/{h}" for r, h in BURSTS}
            )
            for r, h in BURSTS:
                q = bursts[f"{r}/{h}"]
                counts(q, (*METRICS, "high", "spikes"))
                baseline = queue[name(r, STEP, "mixed")]
                require(q["served"] + q["overflow"] == c["accounts"])
                require(q["hits"] + q["stale"] + q["dropped"] == c["winners"])
                require(q["carried"] == 0 and q["served"] <= meta["slots"] * r)
                require(q["fast"] <= min(q["hits"], meta["fast"]))
                require(q["returned"] <= min(q["hits"], meta["returned"]))
                require(q["high"] <= min(PEAK, h * r, max(map(int, data["slots"]))))
                require(
                    (q["high"] > r) == (q["spikes"] > 0)
                    and q["spikes"] * (r + 1) <= q["served"]
                )
                require(
                    q["served"] >= baseline["served"] and q["hits"] >= baseline["hits"]
                )
                if h == 1:
                    require(
                        q["served"] == baseline["served"]
                        and q["dropped"] == baseline["dropped"]
                    )
                    require(
                        q["fast"] >= baseline["fast"]
                        and q["returned"] >= baseline["returned"]
                    )
    return doc


def load():
    require(f.history.digest(OUT) == PIN)
    doc = verify(json.loads(OUT.read_bytes()))
    require(f.raw(doc) == OUT.read_bytes())
    return doc


def combine(doc, months=MONTHS):
    def total(*path):
        result = Counter()
        for month in months:
            r = doc["parts"][month]
            for key in path:
                r = r[key]
            result.update(r)
        return result

    def roll(arm, key):
        result = total(arm, "rollover", key)
        result["high"] = max(
            doc["parts"][m][arm]["rollover"][key]["high"] for m in months
        )
        return result

    return {
        "counts": total("counts"),
        **{
            arm: {
                **{k: total(arm, k) for k in ("counts", "products", "slots")},
                "queue": {name(*k): total(arm, "queue", name(*k)) for k in KEYS},
                "rollover": {f"{r}/{h}": roll(arm, f"{r}/{h}") for r, h in BURSTS},
            }
            for arm in ARMS
        },
    }


def quantile(histogram, per_mille):
    require(0 < per_mille <= 1000 and histogram)
    n = (per_mille * sum(histogram.values()) + 999) // 1000
    for key in sorted(histogram, key=int):
        n -= histogram[key]
        if n <= 0:
            return int(key)
    raise ValueError("empty histogram")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--archives", type=Path)
    args = p.parse_args()
    doc = load()
    if args.archives:
        require(f.raw(verify(collect(args.archives))) == OUT.read_bytes())
    for months in (MONTHS, MONTHS[1:]):
        run = combine(doc, months)
        print(months, dict(run["counts"]))
        for arm in ARMS:
            part = run[arm]
            print(arm, dict(part["counts"]))
            for key in ("products", "slots"):
                print(
                    key,
                    "zero p95 p99 p99.9 maximum",
                    part[key]["0"],
                    *(quantile(part[key], p) for p in (950, 990, 999, 1000)),
                )
            print("rate/ttl/order", *METRICS)
            for row in KEYS:
                print(name(*row), *(part["queue"][name(*row)][k] for k in METRICS))
            print("rollover refill/periods", *METRICS, "spikes", "high")
            for key, vals in part["rollover"].items():
                print("rollover", key, *(vals[k] for k in (*METRICS, "spikes", "high")))


if __name__ == "__main__":
    main()
