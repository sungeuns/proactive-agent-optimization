"""Bound same-day and retained public quote capacity without moving shopper rights."""

import argparse
import json
from collections import Counter, defaultdict, deque
from pathlib import Path

from . import catch_renew_roundtrip_prices as trial
from .catch_renew_bank import digest, need

bank = trial.bank
PLAN = bank.ROOT / "research/catch-renew-roundtrip-pool-plan.ko.md"
PLAN_HASH = "fe0cca6aeeaf789338acb19e2bcd027b7ae6f4a16445efdb6254201f51c5ff29"
OUT = bank.ROOT / "results/measured/catch-renew-roundtrip-pool.json"
PIN = "85b62f9314383eb082ea489895aec4571d3a9fc6e6cc9fe2a9cf58bb7695949e"
MODES = {
    "today": (0, None),
    "first_today": (0, None),
    "day": (1, None),
    "week": (7, None),
    "limited": (7, 1),
    "quarter": (100, None),
}
KEYS = ("used", "over", "over_days", "peak", "above_peak")


def allocate(load, keep, extra=None, first=False):
    """load maps day to [current-only learned requests, first requests, actual returns]."""
    q = deque()
    used = over = over_days = peak = above_peak = 0
    for day in sorted(load):
        learned, early, demand = load[day]
        grant = early if first else learned
        while q and q[0] + keep < day:
            q.popleft()
        q.extend([day] * grant)
        amount = min(len(q), demand, grant + extra if extra is not None else demand)
        for _ in range(amount):
            q.popleft()
        used += amount
        peak = max(peak, amount)
        over_days += amount > grant
        over += max(0, amount - grant)
        above_peak = max(above_peak, amount - grant)
    return dict(zip(KEYS, (used, over, over_days, peak, above_peak), strict=True))


def decisions(prices, mark, cap, wait):
    # The second date, if any, is unknown when the first choice is made.
    last_pub = last = prices[mark]
    last_date = mark
    pick = None
    for day in range(mark + 1, len(prices)):
        price = prices[day]
        if price <= 0:
            continue
        if price < last:
            if price <= cap:
                first = pick is None
                if first:
                    key = f"{int(last_pub > cap)},{(price > last_pub) - (price < last_pub)},{price * 20 // cap},{int(day >= last_date + 7)}"
                    pick = key in wait
                    check = not pick
                else:
                    check = pick
                    pick = None
                yield day, int(check), int(first), int(last > cap)
            last_pub = price
            last_date = day
        last = price


def merge(rows):
    v = {k: 0 for k in KEYS}
    for row in rows:
        for k in KEYS:
            v[k] = max(v[k], row[k]) if "peak" in k else v[k] + row[k]
    return v


def quarter(cache, period):
    reference = trial.base()[period]
    panel, _, meta, daily = bank.read(cache, int(period[:4]), int(period[-1]))
    need(meta == reference["meta"] and daily == reference["daily"])
    doc = trial.verified()
    wait = set(doc["wait"])
    learned = first = episodes = success = 0
    stores = defaultdict(lambda: defaultdict(lambda: [0, 0, 0]))
    sku = {7: Counter(), 100: Counter()}
    for (store, _), prices in panel.items():
        start = next((i for i, x in enumerate(prices) if x > 0), None)
        if start is None:
            continue
        cap = prices[start] * 95 // 100
        mark = next(
            (d for d in range(start + 7, len(prices), 7) if 0 < prices[d] <= cap), None
        )
        if mark is None:
            continue
        daily = {}
        for t, a, b, r in decisions(prices, mark, cap, wait):
            daily[t] = (a, b, r)
            learned += a
            first += b
            episodes += r
            success += a * r
            row = stores[store][t]
            row[0] += a
            row[1] += b
            row[2] += r
        if daily:
            for days, totals in sku.items():
                v = allocate(daily, days)
                totals["used"] += v["used"]
                totals["over"] += v["over"]
    results = {
        mode: merge(
            allocate(s, days, max_extra, mode == "first_today") for s in stores.values()
        )
        for mode, (days, max_extra) in MODES.items()
    }
    data = {
        "learned": learned,
        "first": first,
        "episodes": episodes,
        "hits": success,
        "baseline_peak": max(x[0] for s in stores.values() for x in s.values()),
        "stores": len(stores),
        "results": results,
        "sku": {str(d): dict(x) for d, x in sku.items()},
    }
    validate(data, doc["data"][period])
    return data


def validate(part, ref):
    a = ref["arms"]
    g = ref["groups"]
    need(
        part["learned"] == a["learned"]["requests"]
        and part["hits"] == a["learned"]["hits"]
    )
    need(
        part["first"] == a["first"]["requests"]
        and part["episodes"] == a["prior"]["hits"] + g["both"]
    )
    r = part["results"]
    need(set(r) == set(MODES))
    for mode, v in r.items():
        need(set(v) == set(KEYS) and all(type(x) is int and x >= 0 for x in v.values()))
        need(
            v["used"]
            <= min(
                part["episodes"], part["first" if mode == "first_today" else "learned"]
            )
        )
        need(v["over_days"] <= v["over"] <= v["used"])
        if mode.endswith("today"):
            need(v["over"] == v["above_peak"] == 0)
        if mode == "limited":
            need(v["above_peak"] <= 1 and v["over"] == v["over_days"])
    need(
        part["hits"]
        <= r["today"]["used"]
        <= r["day"]["used"]
        <= r["week"]["used"]
        <= r["quarter"]["used"]
    )
    need(r["today"]["used"] <= r["limited"]["used"] <= r["week"]["used"])
    for d, m in (("7", "week"), ("100", "quarter")):
        z = part["sku"][d]
        need(
            part["hits"] <= z["used"] <= r[m]["used"]
            and z["used"] == part["hits"] + z["over"]
        )


def prepare(parts):
    return {"plan": PLAN_HASH, "source": trial.PIN, "data": parts}


def audit(doc):
    need(doc["plan"] == digest(PLAN) == PLAN_HASH and doc["source"] == trial.PIN)
    reference = trial.verified()
    need(set(doc["data"]) == set(trial.PERIODS))
    for key, part in doc["data"].items():
        validate(part, reference["data"][key])


def verified():
    need(digest(OUT) == PIN)
    doc = json.loads(OUT.read_bytes())
    audit(doc)
    return doc


def summary(doc, periods):
    rows = [doc["data"][p] for p in periods]
    return {
        **{
            k: sum(x[k] for x in rows) for k in ("learned", "first", "episodes", "hits")
        },
        "peak": max(x["baseline_peak"] for x in rows),
        "sku": {d: sum(x["sku"][d]["used"] for x in rows) for d in ("7", "100")},
        "results": {mode: merge(x["results"][mode] for x in rows) for mode in MODES},
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--replay", action="store_true")
    p.add_argument("--cache", default=bank.CACHE, type=Path)
    args = p.parse_args()
    d = verified()
    if args.replay:
        for key in trial.PERIODS:
            need(quarter(args.cache, key) == d["data"][key])
    print(summary(d, trial.PERIODS[1:]))


if __name__ == "__main__":
    main()
