"""PriceCatcher day 15 and day 22 cohorts with simulated common shipping fees."""

import argparse
import hashlib
import json
from collections import defaultdict
from functools import lru_cache
from statistics import median

from tools.sale_times import require, unique

from . import wake_history as wake

OUT = wake.OUT.with_name("frontier-history.json")
PLAN = OUT.parents[1] / "research/frontier-history-plan.ko.md"
PLAN_PIN = "28520970c958521b554ae641f23351b2c4778f0fd7feec115cb5fe2194dd4832"
PIN = "06474147f4e7f73c149879ab50645334862c9b5bc253f39cd1576b4fb4d48637"
METHODS = (
    "daily",
    "below",
    "drop",
    "price",
    "total",
    "either",
    "total2",
    "pair",
    "pair2",
    "bounded",
)
GOALS = ("plain", "merchandise90", "total90")
TERMS = ("reduced", "fixed")
OLD, NEW, MERGED = LATE = ("original", "fresh", "merged")
# day 16 = bit zero, day 23 = bit seven
AFTER = ((1 << 7) - 1) << 7
union = wake.carry.union
episode = wake.carry.base.first_run


def rate(m, day, reduced):
    fee = max(1, (m + 5) // 10)
    threshold = (
        (m * 3 + 3) // 4 if reduced and day in (18, 21, 24, 27) else (m * 3 + 1) // 2
    )
    return fee, threshold


def trace(initial, observations, start=0):
    """Process only available quotes. A repeated earlier observation counts again."""
    daily = below = drop = price = total = total2 = pair = pair2 = 0
    plain = merch90 = total90 = 0
    last = initial
    prior = []
    for i, quote in enumerate(observations, start):
        if quote is None:
            continue
        bit = 1 << i
        daily |= bit
        value, delivered = quote
        previous = last
        last = value
        if value >= initial:
            continue
        below |= bit
        if value < previous:
            drop |= bit
        cheaper = lower = joint = 0
        for p, d in prior:
            cheaper += p <= value
            lower += d <= delivered
            joint += p <= value and d <= delivered
        if not cheaper:
            price |= bit
        if not lower:
            total |= bit
        if lower < 2:
            total2 |= bit
        if not joint:
            pair |= bit
        if joint < 2:
            pair2 |= bit
        prior.append(quote)
        # Local price and total caps do not alter the public record.
        if delivered <= initial:
            plain |= bit
            if value * 10 <= initial * 9:
                merch90 |= bit
            if delivered * 10 <= initial * 9:
                total90 |= bit
    bounded = pair & plain
    return (
        daily,
        below,
        drop,
        price,
        total,
        price | total,
        total2,
        pair,
        pair2,
        bounded,
    ), (plain, merch90, total90)


@lru_cache(maxsize=65536)
def history(m, reduced, values):
    def amounts(day, value):
        if value is None:
            return None
        fee, minimum = rate(m, day, reduced)
        return value, value + (fee if value < minimum else 0)

    quotes = [amounts(i, p) for i, p in enumerate(values[1:], 16)]
    methods, elig = trace(values[0], quotes)
    if values[7] is None:
        fresh = 0
        late = (0, 0, 0)
    else:
        reset, late = trace(values[7], quotes[7:], 7)
        fresh = reset[METHODS.index("pair")]
    return methods, elig, fresh, late


def bucket(keys):
    return {k: dict(messages=0, rows=0, **{g: [0, 0, 0] for g in GOALS}) for k in keys}


def empty():
    return {
        "groups": 0,
        "registered": 0,
        "lateRegistered": 0,
        "lossDays": 0,
        "now": bucket(METHODS),
        "lost": bucket(METHODS),
        "late": bucket(LATE),
    }


def add(stats, masks, goals, loss=0):
    stats["messages"] += union(masks).bit_count()
    stats["rows"] += sum(x.bit_count() for x in masks)
    for key, targets in zip(GOALS, goals, strict=True):
        s = stats[key]
        for i, first, run, full in targets:
            seen = masks[i] & ~loss
            if seen & first:
                s[0] += 1
            if seen & run:
                s[1] += 1
            if seen & full:
                s[2] += 1


def targets(cases):
    return [
        [(i, v & -v, episode(v), v) for i, v in enumerate(rows) if v]
        for rows in zip(*cases, strict=True)
    ]


def group(table, m, reduced, series):
    rows, goals, new, late = zip(*(history(m, reduced, v) for v in series), strict=True)
    table["groups"] += 1
    table["registered"] += len(series)
    table["lateRegistered"] += sum(v[7] is not None for v in series)
    masks = dict(zip(METHODS, zip(*rows, strict=True), strict=True))
    any_sale = union(masks["below"])
    loss = any_sale & -any_sale
    table["lossDays"] += bool(loss)
    active = targets(goals)
    for name, r in masks.items():
        add(table["now"][name], r, active)
        add(table["lost"][name], r, active, loss)
    late_goals = targets(late)
    old = [v & AFTER for v in masks["pair"]]
    merged = [a | b for a, b in zip(old, new, strict=True)]
    for name, r in zip(LATE, (old, new, merged), strict=True):
        add(table["late"][name], r, late_goals)


def measure(month, catalog, days):
    require(len(days) == 15)
    by_store = defaultdict(list)
    for k, v in days[0].items():
        by_store[catalog[k][0]].append(v)
    medians = {k: int(median(v)) for k, v in by_store.items()}
    stats = {k: empty() for k in TERMS}
    for batch in wake.carry.groups.assign(month, catalog, days[0]):
        m = medians[catalog[batch[0][0]][0]]
        series = [tuple(d.get(i) for d in days) for i, _ in batch]
        for term in TERMS:
            group(stats[term], m, term == "reduced", series)
    history.cache_clear()
    return stats


def combine(rows):
    x = rows[0]
    if type(x) is dict:
        return {k: combine([r[k] for r in rows]) for k in x}
    if type(x) is list:
        return [sum(col) for col in zip(*rows, strict=True)]
    require(all(type(n) is int and n >= 0 for n in rows))
    return sum(rows)


def build():
    months = {}
    for month in sorted(wake.SOURCES):
        months[month] = measure(month, *wake.load(month))
        print(month, months[month]["reduced"]["groups"], flush=True)
    return {
        "sources": wake.SOURCES,
        "plan": PLAN_PIN,
        "prior": wake.PIN,
        "months": months,
        "all": combine(list(months.values())),
    }


def validate(table, n):
    require(
        table["groups"] == n
        and 0 <= table["lateRegistered"] <= table["registered"] == 5 * n
    )
    require(0 <= table["lossDays"] <= n)
    now = table["now"]
    loss = table["lost"]
    late = table["late"]
    for rows in (now, loss, late):
        mm = LATE if rows is late else METHODS
        require(set(rows) == set(mm))
        for row in rows.values():
            require(set(row) == {"messages", "rows", *GOALS})
            require(0 <= row["messages"] <= row["rows"] <= 5 * row["messages"])
            require(row["messages"] <= n * (7 if rows is late else 14))
            for g in GOALS:
                first, run, ever = row[g]
                require(
                    0
                    <= first
                    <= run
                    <= ever
                    <= table["lateRegistered" if rows is late else "registered"]
                )
    # Under this simulated policy the fee is either zero or the same
    # store-wide positive amount. With two possible fees, independent new
    # records match the frontier. This is not true for three distinct fees.
    for data in (now, loss):
        require(data["either"] == data["pair"])
    for k in METHODS:
        for metric in ("messages", "rows"):
            require(now[k][metric] == loss[k][metric])
            require(now[k][metric] <= now["daily"][metric])
            if k != "daily":
                require(now[k][metric] <= now["below"][metric])
        for g in GOALS:
            for j in range(3):
                require(loss[k][g][j] <= now[k][g][j] <= now["daily"][g][j])
                require(loss[k][g][j] <= loss["daily"][g][j])
    for metric in ("messages", "rows"):
        require(now["bounded"][metric] <= now["pair"][metric] <= now["pair2"][metric])
        require(now["price"][metric] <= now["either"][metric] <= now["pair"][metric])
        require(now["total"][metric] <= now["either"][metric])
        require(now["total"][metric] <= now["total2"][metric] <= now["pair2"][metric])
        a, b, c = [late[k][metric] for k in LATE]
        require(max(a, b) <= c <= a + b)
    for g in GOALS:
        ideal = now["daily"][g]
        require(ideal[0] == ideal[1] == ideal[2])
        require(late[NEW][g] == late[MERGED][g])
        require(late[NEW][g][0] == late[NEW][g][1] == late[NEW][g][2])
        require(late[OLD][g][2] <= late[NEW][g][2])
        for key in ("below", "bounded", "pair", "pair2"):
            require(now[key][g] == ideal)
        require(loss["pair2"][g] == loss["below"][g] == loss["daily"][g])
        if g != "merchandise90":
            require(now["total"][g] == ideal)
            require(loss["total2"][g] == loss["daily"][g])


def verify(data):
    raw = wake.OUT.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == data["prior"] == wake.PIN)
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == data["plan"] == PLAN_PIN)
    require(data["sources"] == wake.SOURCES)
    months = data["months"]
    require(set(months) == set(wake.SOURCES))
    require(data["all"] == combine(list(months.values())))
    refs = json.loads(raw, object_pairs_hook=unique)
    for month, stats in (*months.items(), ("all", data["all"])):
        ref = refs["all"] if month == "all" else refs["months"][month]
        require(set(stats) == set(TERMS))
        for t in stats.values():
            validate(t, ref["groups"])
            require(
                t["lossDays"]
                <= ref["cases"]["now"]["once"]["sent"]
                <= t["now"]["price"]["messages"]
                <= t["now"]["below"]["messages"]
            )
            require(t["now"]["price"]["rows"] >= ref["eligible"])
        for k in ("daily", "below", "price", "drop"):
            for metric in ("messages", "rows"):
                require(
                    stats["reduced"]["now"][k][metric]
                    == stats["fixed"]["now"][k][metric]
                )
    return data


def encode(data):
    return (json.dumps(data, sort_keys=True, indent=2) + "\n").encode()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    flags = p.add_mutually_exclusive_group()
    flags.add_argument("--record", action="store_true")
    flags.add_argument("--replay", action="store_true")
    args = p.parse_args()
    if args.record:
        OUT.write_bytes(encode(verify(build())))
    raw = OUT.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if not args.record:
        require(digest == PIN)
    data = verify(json.loads(raw, object_pairs_hook=unique))
    if args.replay:
        require(encode(build()) == raw)
    print("Frontier", digest, data["all"]["reduced"]["now"]["daily"]["merchandise90"])


if __name__ == "__main__":
    main()
