"""Replay empirical price crossings with hypothetical intraday arrivals and deadlines."""

import argparse
import json
from collections import defaultdict, deque
from pathlib import Path

from . import catch_renew_roundtrip_pool as pool
from .catch_renew_bank import digest

bank = pool.bank
PERIODS = pool.trial.PERIODS
PLAN = bank.ROOT / "research/catch-renew-stream-plan.ko.md"
PLAN_HASH = "6a3f88504eab23b12cbb7a0955e7d456861d357a4b0645dc29cae1e3e9cae077"
OUT = bank.ROOT / "results/measured/catch-renew-stream.json"
PIN = "a50db4cbc4adf7ca9c1348d0a0ca9cc378625177749458738d7703199ece42d6"
MODES = {"limited": 1, "week": None}
CASES = ("spread", "reverse", "burst", "serial", "before", "after")
POLICIES = ("immediate", "fifo", "deadline", "protected")
KEYS = (
    "used",
    "baseline",
    "gained",
    "lost",
    "delayed",
    "slots",
    "delay_max",
    "short",
    "short_hit",
    "expired",
    "unused",
    "over",
    "over_days",
    "peak",
    "above_peak",
)
MAXIMUM = {"delay_max", "peak", "above_peak"}


def need(condition):
    if not condition:
        raise ValueError("inconsistent arrival replay")


def profile(store, sku, date):
    """Deterministic scenario assignment. The source has no intraday timestamps."""
    x = (store * 1_000_003 + sku) * 100_000_007 + date
    x = (x ^ (x >> 30)) * 0xBF58476D1CE4E5B9 & ((1 << 64) - 1)
    x = (x ^ (x >> 27)) * 0x94D049BB133111EB & ((1 << 64) - 1)
    x ^= x >> 31
    return x % 48, (1, 4, 16)[x // 48 % 3]


def prepare(agenda, case):
    days = []
    for day, events in sorted(agenda.items()):
        arrivals = []
        for at, length, sku, grant, target in events:
            if case == "reverse":
                at = 47 - at
            elif case in ("burst", "serial"):
                at %= 4
            elif case in ("before", "after"):
                at = int(bool(grant) == (case == "before"))
                length = 1
            arrivals.append((at, at + length, sku, grant, target))
        days.append((day, sorted(arrivals)))
    return days


def replay(days, policy, extra, serial=False, *, trace=None, end_day=91):
    """Events are (release, exclusive deadline, SKU, grant, demand), ordered by release."""
    need(policy in POLICIES and extra in (1, None))
    tokens = deque()
    used = baseline = gained = lost = delayed = slots = delay_max = 0
    short = short_hit = expired = over = over_days = peak = above_peak = 0
    for day, events in days:
        while tokens and tokens[0] + 7 < day:
            tokens.popleft()
            expired += 1
        published = spent = i = 0
        pending = []
        t = 0
        while i < len(events) or pending:
            if not pending:
                t = events[i][0]
            while i < len(events) and events[i][0] == t:
                at, until, sku, grant, target = events[i]
                i += 1
                if grant:
                    tokens.append(day)
                    published += 1
                if target:
                    baseline += grant
                    short += int(until - at == 1)
                    pending.append((until, at, sku, grant))
            capacity = len(tokens)
            if extra is not None:
                capacity = min(capacity, published + extra - spent)
            if serial:
                capacity = min(1, capacity)
            pending = [job for job in pending if job[0] > t]
            if capacity and pending:
                if len(pending) > 1:
                    if policy == "fifo":
                        pending.sort(key=lambda x: (x[1], x[0], x[2]))
                    elif policy == "protected":
                        pending.sort(key=lambda x: (-x[3], x[0], x[1], x[2]))
                    else:
                        pending.sort()
                for until, at, sku, grant in pending[:capacity]:
                    tokens.popleft()
                    spent += 1
                    gained += 1 - grant
                    short_hit += int(until - at == 1)
                    if t > at:
                        delayed += 1
                        slots += t - at
                        delay_max = max(delay_max, t - at)
                    if trace is not None:
                        trace.append((day, t, sku))
                del pending[:capacity]
            if policy == "immediate":
                pending.clear()
            if not serial:
                # Until another publication, only expiry is possible.
                if i == len(events):
                    break
                t = events[i][0]
            else:
                t += 1
        used += spent
        over += max(0, spent - published)
        over_days += int(spent > published)
        peak = max(peak, spent)
        above_peak = max(above_peak, spent - published)
    lost = baseline + gained - used
    while tokens and tokens[0] + 7 < end_day:
        tokens.popleft()
        expired += 1
    values = (
        used,
        baseline,
        gained,
        lost,
        delayed,
        slots,
        delay_max,
        short,
        short_hit,
        expired,
        len(tokens),
        over,
        over_days,
        peak,
        above_peak,
    )
    return dict(zip(KEYS, values, strict=True))


def merge(rows):
    out = dict.fromkeys(KEYS, 0)
    for r in rows:
        for k, v in r.items():
            out[k] = max(out[k], v) if k in MAXIMUM else out[k] + v
    return out


def collect(panel, dates, wait):
    stores = defaultdict(lambda: defaultdict(list))
    count = learned = episodes = hits = 0
    for (store, sku), prices in panel.items():
        start = next((i for i, x in enumerate(prices) if x > 0), None)
        if start is None:
            continue
        cap = prices[start] * 95 // 100
        mark = next(
            (d for d in range(start + 7, len(prices), 7) if 0 < prices[d] <= cap), None
        )
        if mark is None:
            continue
        for d, grant, _, target in pool.decisions(prices, mark, cap, wait):
            count += 1
            if not grant and not target:
                continue
            learned += grant
            episodes += target
            hits += grant * target
            stores[store][d].append(
                (*profile(store, sku, dates[d]), sku, grant, target)
            )
    return stores, {
        "drops": count,
        "learned": learned,
        "episodes": episodes,
        "hits": hits,
    }


def arms():
    for case in CASES:
        for mode, extra in MODES.items():
            for policy in POLICIES[:1] if case in ("before", "after") else POLICIES:
                yield case, mode, extra, policy


def quarter(cache, period):
    ref = pool.trial.base()[period]
    panel, dates, meta, daily = bank.read(cache, int(period[:4]), int(period[-1]))
    need(meta == ref["meta"] and daily == ref["daily"])
    stores, counts = collect(panel, dates, set(pool.trial.verified()["wait"]))
    del panel
    rows = {}
    for case in CASES:
        plans = [prepare(a, case) for a in stores.values()]
        for c, mode, extra, policy in arms():
            if case != c:
                continue
            rows[f"{case}/{mode}/{policy}"] = merge(
                replay(d, policy, extra, case == "serial", end_day=len(dates) - 1)
                for d in plans
            )
    result = {"counts": counts, "rows": rows}
    validate(result, pool.verified()["data"][period])
    return result


def validate(part, ref):
    n = part["counts"]
    need(all(n[k] == ref[k] for k in ("learned", "episodes", "hits")))
    need(n["drops"] >= n["learned"] + n["episodes"] - n["hits"])
    rows = part["rows"]
    need(set(rows) == {f"{case}/{mode}/{p}" for case, mode, _, p in arms()})
    for case, mode, extra, policy in arms():
        r = rows[f"{case}/{mode}/{policy}"]
        ceiling = ref["results"][mode]
        need(set(r) == set(KEYS) and all(type(v) is int and v >= 0 for v in r.values()))
        need(r["baseline"] == n["hits"])
        need(r["used"] == r["baseline"] + r["gained"] - r["lost"] <= ceiling["used"])
        need(r["used"] + r["expired"] + r["unused"] == n["learned"])
        need(r["lost"] <= r["baseline"] and r["gained"] <= n["episodes"] - n["hits"])
        need(
            r["delayed"] <= r["used"]
            and r["delayed"] <= r["slots"] <= 15 * r["delayed"]
        )
        need(r["short_hit"] <= r["short"] <= n["episodes"])
        need(r["short_hit"] + r["delayed"] <= r["used"])
        need(r["over_days"] <= r["over"] <= r["used"] and r["delay_max"] < 16)
        if extra is not None:
            need(r["over"] == r["over_days"] and r["above_peak"] <= extra)
        if case == "after":
            need(all(r[k] == v for k, v in ceiling.items()))
        if policy == "immediate":
            need(not r["delayed"])
        if policy == "protected" and case != "serial":
            need(not r["lost"])
        if case not in ("before", "after"):
            need(r["short"] == rows["spread/limited/immediate"]["short"])


def audit(doc):
    need(doc["plan"] == PLAN_HASH == digest(PLAN) and doc["source"] == pool.PIN)
    ref = pool.verified()["data"]
    need(set(doc["data"]) == set(PERIODS))
    for key, part in doc["data"].items():
        validate(part, ref[key])


def verified():
    need(digest(OUT) == PIN)
    doc = json.loads(OUT.read_bytes())
    audit(doc)
    return doc


def summary(doc, periods=PERIODS[1:]):
    data = [doc["data"][p] for p in periods]
    return {
        "counts": {k: sum(d["counts"][k] for d in data) for k in data[0]["counts"]},
        "rows": {k: merge(d["rows"][k] for d in data) for k in data[0]["rows"]},
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--replay", action="store_true")
    p.add_argument("--cache", type=Path, default=bank.CACHE)
    args = p.parse_args()
    doc = verified()
    if args.replay:
        for period in PERIODS:
            need(quarter(args.cache, period) == doc["data"][period])
    s = summary(doc)
    print(s["counts"])
    print({k: r["used"] for k, r in s["rows"].items() if k.startswith("spread/")})


if __name__ == "__main__":
    main()
