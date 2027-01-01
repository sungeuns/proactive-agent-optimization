"""Replay delayed shipping terms separately from the daily current price feed."""

import argparse
import hashlib
import json
from collections import defaultdict
from functools import lru_cache
from statistics import median

from tools.sale_times import require, unique

from . import bounds_grid as grid

base = grid.base
prior = base.prior
OUT = grid.OUT.with_name("meter-history.json")
PLAN = grid.PLAN.with_name("meter-history-plan.ko.md")
PLAN_PIN = "2813018267e66b02c42b0ed701af96eb9d5e99d7d9100abc14ed3f5f7f9da213"
PIN = "eac06c61cbb7c0f41291a6e39b7af45f48f8fe8842aabab5172a1083e6fe30c0"
DAYS = tuple(range(16, 30))
PROMOS = (18, 21, 24, 27)
CHANGES = tuple(d for d in DAYS if (d in PROMOS) != (d - 1 in PROMOS))
ARMS = (
    "price",
    "record",
    "edges",
    "dayLate",
    "weekly",
    "shift",
    "current",
    "selective",
    "signal",
    "missing",
)
CASES = {"standard": (10, 100), "tight": (10, 90), "higherFee": (20, 90)}
METRICS = (
    "first",
    "ever",
    "checks",
    "over",
    "onceFirst",
    "onceEver",
    "onceChecks",
    "onceOver",
)
READS = ("daily", "ambiguous", "selective", "cached", "missing")


def first(mask):
    return mask & -mask


def score(target, tries):
    match = first(target & tries)
    checks = ((match * 2 - 1) & tries).bit_count() if match else tries.bit_count()
    ok = int(bool(match))
    ontime = int(bool(match) and match == first(target))
    attempt = first(tries)
    success = int(bool(attempt & target))
    return (
        ontime,
        ok,
        checks,
        checks - ok,
        int(success and attempt == first(target)),
        success,
        int(bool(tries)),
        int(bool(tries)) - success,
    )


def reduced(mode, day):
    if mode == "dayLate":
        day -= 1
    elif mode == "weekly":
        day = 15 + (day - 15) // 7 * 7
    elif mode == "shift":
        day = 24 if day >= 24 else (17 if day >= 17 else 15)
    elif mode == "missing" and day == 18:
        return False
    return day in PROMOS


def reads(mask, miss=False):
    """Initial read, then the first useful read after each received invalidation."""
    invalid = False
    count = 1
    for i, day in enumerate(DAYS):
        if day in CHANGES and not (miss and day == 18):
            invalid = True
        if invalid and mask & (1 << i):
            count += 1
            invalid = False
    return count


def choose(mode, obs):
    """Previously skipped rows are dominated by a known published quote."""
    known = []
    sent = attempts = need = 0
    for bit, day, price, lo, hi, personal, ceiling in obs:
        if mode in ("selective", "signal", "missing"):
            if any(p <= price and total <= lo for p, total in known):
                continue
            if lo != hi:
                need |= bit
        lower, upper = lo, hi
        if mode != "edges" and lo != hi:
            lower = upper = lo if reduced(mode, day) else hi
        if any(p <= price and total <= lower for p, total in known):
            continue
        known.append((price, upper))
        sent |= bit
        if personal and lower <= ceiling:
            attempts |= bit
    return sent, attempts, need


@lru_cache(maxsize=65536)
def trace(m, fee_pct, cap_pct, initial, values):
    fee = max(1, (m * fee_pct + 50) // 100)
    low, high = (m * 3 + 3) // 4, (m * 3 + 1) // 2
    ceiling = initial * cap_pct // 100
    minimum = initial
    target = sale = record = budget = ambiguous = 0
    obs = []
    for day, price in zip(DAYS, values, strict=True):
        if price is None or price >= initial:
            continue
        bit = 1 << (day - 16)
        sale |= bit
        if price < minimum:
            minimum = price
            record |= bit
        lo = price + fee * (price < low)
        hi = price + fee * (price < high)
        if lo != hi:
            ambiguous |= bit
        personal = price * 10 <= initial * 9
        if personal and price <= ceiling:
            budget |= bit
            if (lo if day in PROMOS else hi) <= ceiling:
                target |= bit
        obs.append((bit, day, price, lo, hi, personal, ceiling))
    arms = [(sale, budget, 0), (record, budget & record, 0)]
    if not obs:
        return 0, 0, ((0, 0, 0),) * len(ARMS)
    for mode in ARMS[2:]:
        arms.append(choose(mode, obs))
    full = base.select(
        [
            (b, p, lo if day in PROMOS else hi, lo if day in PROMOS else hi)
            for b, day, p, lo, hi, _, _ in obs
        ]
    )[0]
    require(arms[6][0] == full and arms[6][:2] == arms[7][:2] and arms[7] == arms[8])
    return target, ambiguous, tuple(arms)


def blank():
    return {
        "eligible": 0,
        "rows": [0] * len(ARMS),
        "messages": [0] * len(ARMS),
        "reads": [0] * len(READS),
        "performance": {k: [0] * len(METRICS) for k in ARMS},
    }


def group(stats, m, case, series):
    all_days = [0] * len(ARMS)
    ambiguous = need = missing = 0
    for initial, values in series:
        target, uncertain, arms = trace(m, *case, initial, values)
        ambiguous |= uncertain
        need |= arms[7][2]
        missing |= arms[9][2]
        stats["eligible"] += bool(target)
        for i, (sent, tries, _) in enumerate(arms):
            if not sent:
                continue
            all_days[i] |= sent
            stats["rows"][i] += sent.bit_count()
            if tries:
                values_out = stats["performance"][ARMS[i]]
                for j, n in enumerate(score(target, tries)):
                    values_out[j] += n
    for i, mask in enumerate(all_days):
        stats["messages"][i] += mask.bit_count()
    return ambiguous, need, missing


def measure(month, catalog, days):
    stores = defaultdict(list)
    for key, price in days[0].items():
        stores[catalog[key][0]].append(price)
    middle = {s: int(median(v)) for s, v in stores.items()}
    totals = {name: blank() for name in CASES}
    masks = {name: defaultdict(lambda: [0, 0, 0]) for name in CASES}
    groups = 0
    for batch in prior.wake.carry.groups.assign(month, catalog, days[0]):
        store = catalog[batch[0][0]][0]
        require(len(batch) == 5 and all(catalog[i][0] == store for i, _ in batch))
        groups += 1
        series = [(days[0][i], tuple(d.get(i) for d in days[1:])) for i, _ in batch]
        for name, case in CASES.items():
            combined = masks[name][store]
            for k, mask in enumerate(group(totals[name], middle[store], case, series)):
                combined[k] |= mask
    trace.cache_clear()
    count = len(masks["standard"])
    for name, by_store in masks.items():
        for ambiguous, needed, missing in by_store.values():
            for j, n in enumerate(
                (
                    14,
                    ambiguous.bit_count(),
                    needed.bit_count(),
                    reads(needed),
                    reads(missing, True),
                )
            ):
                totals[name]["reads"][j] += n
    return {
        "stores": count,
        "groups": groups,
        "signals": count * len(CHANGES),
        "cases": totals,
    }


def build():
    months = {}
    for month in sorted(prior.wake.SOURCES):
        months[month] = measure(month, *prior.wake.load(month))
        print(month, months[month]["stores"], flush=True)
    return {
        "months": months,
        "total": prior.combine(list(months.values())),
        "grid": grid.PIN,
        "bounds": base.PIN,
        "plan": PLAN_PIN,
        "arms": list(ARMS),
        "metrics": list(METRICS),
        "reads": list(READS),
    }


def verify(data):
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == data["plan"] == PLAN_PIN)
    require(
        data["metrics"] == list(METRICS)
        and data["arms"] == list(ARMS)
        and data["reads"] == list(READS)
    )
    for name, source in (("grid", grid), ("bounds", base)):
        require(
            hashlib.sha256(source.OUT.read_bytes()).hexdigest()
            == data[name]
            == source.PIN
        )
    previous = json.loads(base.OUT.read_bytes(), object_pairs_hook=unique)
    sensitivity = json.loads(grid.OUT.read_bytes(), object_pairs_hook=unique)
    require(set(data["months"]) == set(prior.wake.SOURCES))
    require(data["total"] == prior.combine(list(data["months"].values())))
    for month, item in data["months"].items():
        ref = previous["months"][month]["reduced"]
        shops = item["stores"]
        require(
            0 < shops <= item["groups"] == ref["groups"]
            and item["signals"] == shops * 8
        )
        require(set(item["cases"]) == set(CASES))
        for name, (fee, cap) in CASES.items():
            x = item["cases"][name]
            n = x["eligible"]
            expected = sensitivity["months"][month]["rows"][
                grid.SCENARIOS.index((fee, 10, cap))
            ]
            p = x["performance"]
            require(
                expected
                == [n, p["price"][2], p["edges"][2], p["price"][4], p["edges"][4]]
            )
            daily, ambiguous, needed, cached, missing = x["reads"]
            require(0 <= needed <= ambiguous <= daily == 14 * shops)
            require(
                shops <= cached <= min(9 * shops, needed + shops)
                and shops <= missing <= 8 * shops
            )
            require(set(p) == set(ARMS))
            require(len(x["rows"]) == len(x["messages"]) == len(ARMS))
            for i, arm in enumerate(ARMS):
                rows = x["rows"][i]
                messages = x["messages"][i]
                require(
                    0 <= messages <= rows <= 5 * messages
                    and messages <= 14 * item["groups"]
                )
                a, b, c, d, e, f, g, h = p[arm]
                require(
                    0 <= e <= a <= b <= n and e <= f <= b and c == b + d and g == f + h
                )
                require(
                    0 <= h <= d
                    and 0 <= f <= g <= min(c, ref["registered"])
                    and c <= rows
                )
                if arm in ("current", "selective", "signal"):
                    require(p[arm] == [n, n, n, 0, n, n, n, 0])
                    require(rows == x["rows"][6] and messages == x["messages"][6])
            if name == "standard":
                require(ambiguous == ref["probeDays"])
                for i, old in ((0, "all"), (1, "record"), (2, "edges"), (6, "exact")):
                    target = ref["arms"][old]
                    require(
                        x["rows"][i] == target["rows"]
                        and x["messages"][i] == target["messages"]
                    )
                    require(p[ARMS[i]][:4] == [target["now"][j] for j in (0, 2, 3, 4)])
        for key in ("rows", "messages", "reads"):
            require(item["cases"]["standard"][key] == item["cases"]["tight"][key])
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--record", action="store_true")
    mode.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.record:
        content = prior.encode(verify(build()))
        with OUT.open("xb") as f:
            f.write(content)
    raw = OUT.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    require(args.record or digest == PIN)
    data = verify(json.loads(raw, object_pairs_hook=unique))
    if args.replay:
        require(prior.encode(build()) == raw)
    print("Meter", digest, data["total"]["stores"])


if __name__ == "__main__":
    main()
