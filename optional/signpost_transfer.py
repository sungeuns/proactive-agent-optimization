"""Service discovery before or at an assumed enrollment, from aggregate electronics counts."""

import argparse
import csv
import gzip
import json
from collections import defaultdict
from datetime import timedelta
from fractions import Fraction
from pathlib import Path

from tools.sale_times import require, unique

from . import booth_transfer as booth
from .fold import digest

old = booth.old
OUT = booth.OUT.with_name("signpost-transfer.json")
PLAN = booth.PLAN.with_name("signpost-transfer-plan.ko.md")
PIN = "9736c0a783fec9198574422ee7f0b2953f93d96794aecd8573bba48095dea067"
HOURS = (6, 24, 168, 720)
RATES = booth.RATES
FALLBACKS = (0, Fraction(1, 10), 1)
SIGNUP = 10 * 86400


def views(path):
    lookup = {
        (first + timedelta(days=day)).isoformat(): (first.isoformat(), day)
        for first in old.WINDOWS
        for day in range(10)
    }
    groups = {first.isoformat(): defaultdict(list) for first in old.WINDOWS}
    with gzip.open(path, "rt", newline="") as f:
        rows = csv.reader(f)
        require(next(rows) == old.pool.HEADER.split(","))
        for stamp, event, _, _, _, _, _, owner, _ in rows:
            if event != "view" or stamp[:10] not in lookup:
                continue
            start, day = lookup[stamp[:10]]
            hour, minute, second = map(int, stamp[11:19].split(":"))
            groups[start][int(owner)].append(
                day * 86400 + hour * 3600 + minute * 60 + second
            )
    return groups


def misses(times, ttl, signup):
    """Cold cache. Timestamps are ordered, equal expiry is stale, hits never extend TTL."""
    require(ttl > 0)
    expire = 0
    count = 0
    for t in times:
        if t >= expire:
            count += 1
            expire = t + ttl
    register = int(signup and SIGNUP >= expire)
    return count + register, register


def chunks(size, limit=50):
    require(size > 0 and limit > 0)
    return (size + limit - 1) // limit


def demand(natural, active):
    """Separate measured views from the hypothetical registration and active periods."""
    all_times = sorted(t for times in natural.values() for t in times)
    require(active and active.keys() <= natural.keys())
    longest = [max(lifetimes) for lifetimes in active.values()]
    all_lengths = [d for lengths in active.values() for d in lengths]
    out = {
        "views": len(all_times),
        "visitors": len(natural),
        "enrolling_views": sum(len(natural[k]) for k in active),
        "owners": len(active),
        "items": len(all_lengths),
        "max_items": max(map(len, active.values())),
        "batches50": sum(chunks(len(d)) for d in active.values()),
        "reads": sum(longest),
        "ttl": {},
    }
    for hours in HOURS:
        seconds = 3600 * hours
        ticks = hours // 6
        calls = [misses(times, seconds, o in active) for o, times in natural.items()]
        shared, at_signup = misses(all_times, seconds, True)
        out["ttl"][str(hours)] = {
            "eager_owner": sum(c[0] for c in calls),
            "eager_owner_signup": sum(c[1] for c in calls),
            "eager_shared": shared,
            "eager_shared_signup": at_signup,
            "active_owner": sum(chunks(n, ticks) for n in longest),
            "active_item": sum(chunks(n, ticks) for n in all_lengths),
            "active_shared": chunks(max(longest), ticks),
        }
    return out


def window(panel, natural):
    people, daily, slots = panel
    path = old.adjust(slots)
    active = {}
    draws = {k: old.pool.assignment("counter-participation", k)[0] for k in natural}
    ledgers = {}
    for owner, times in natural.items():
        times.sort()
        subs = old.enroll({owner: people[owner]}, daily)
        if not subs:
            continue
        [(draw, watches)] = subs
        require(draw == draws[owner])
        lengths = []
        for item, cap, _ in watches:
            if item not in ledgers:
                waived = old.pool.assignment("unsignalled-products", item)[0] < 5
                ledgers[item] = old.basis.announcements(path, item, waived, 0, 1)
            lengths.append(
                next((row[0] + 1 for row in ledgers[item] if row[3] <= cap), len(path))
            )
        active[owner] = lengths
    return {
        str(rate): demand(
            {k: v for k, v in natural.items() if draws[k] < rate},
            {k: v for k, v in active.items() if draws[k] < rate},
        )
        for rate in RATES
    }


def sources():
    return {
        p.name: digest(p)
        for p in (
            PLAN,
            booth.OUT,
            Path(booth.__file__),
            Path(old.__file__),
            Path(old.basis.__file__),
        )
    }


def build(path):
    panels, counts = old.panels(path)
    natural = views(path)
    require(digest(path) == old.SHA)
    return {
        "data": counts,
        "source": old.SHA,
        "sources": sources(),
        "windows": {
            start: window(panel, natural[start]) for start, panel in panels.items()
        },
    }


def calls(row):
    return {
        "inline": 0,
        "public": 1,
        "owner": row["owners"],
        "item": row["items"],
        "public_plus_item50": 1 + row["batches50"],
        **{
            k + "_" + hours: n
            for hours, c in row["ttl"].items()
            for k, n in c.items()
            if not k.endswith("_signup")
        },
    }


def costs(c, discovery, *, fallback=0, common=False, retry=False, outage=0):
    """Outage falls back to reading from the start. Both use the same guest-quote mix."""
    f = Fraction(str(outage))
    require(0 <= f <= 1 and type(discovery) is int and discovery >= 0)
    require(type(common) is bool and type(retry) is bool)
    before = booth.costs(c, "inline", fallback)
    p, e = before["poll"], before["publish"]
    require(p > e)
    extra = discovery * (2 if retry else 1)
    charge = 9 if common else 10
    gap = p - e
    margin = p - 10 * e - charge * extra
    slack = margin - 10 * f * gap
    return {
        "poll": p + extra * common,
        "publish": e + f * gap + extra,
        "slack": slack,
        "budget": (p - 10 * (e + f * gap)) // charge,
        "max_outage": None if margin < 0 else margin / (10 * gap),
    }


def rows(data, rate):
    original = booth.load()
    for date, win in data["windows"].items():
        yield date, win[str(rate)], booth.totals(original, 10, rate, date=date)


def limits(trials, key, fallback=0, common=False):
    """All-window limits. A copy is the same public schedule on one more cold host."""
    counts = [calls(row)[key] for _, row, _ in trials]
    costs_ = [
        costs(c, d, fallback=fallback, common=common)
        for (_, _, c), d in zip(trials, counts, strict=True)
    ]
    passed = sum(result["slack"] >= 0 for result in costs_)
    spare = [v["budget"] - d for v, d in zip(costs_, counts, strict=True)]
    copies = [v["budget"] // d for v, d in zip(costs_, counts, strict=True) if d]
    return {
        "calls": sum(counts),
        "passed": passed,
        "all_retried": sum(s >= d for s, d in zip(spare, counts, strict=True)),
        "copies": max(0, min(copies)) if copies else None,
        "retries": min(spare) if min(spare) >= 0 else None,
        "outage": min(v["max_outage"] for v in costs_)
        if passed == len(costs_)
        else None,
    }


def check(data):
    reference = booth.load()
    require(
        data["sources"] == sources()
        and data["source"] == old.SHA
        and data["data"] == reference["data"]
    )
    require(set(data["windows"]) == set(reference["windows"]))
    for rate in RATES:
        for date, row, c in rows(data, rate):
            require(set(data["windows"][date]) == set(map(str, RATES)))
            require(
                row["owners"] == c["users"]
                and row["items"] == c["pairs"]
                and row["reads"] == c["reads"]
            )
            require(row["views"] >= row["visitors"] >= row["owners"])
            require(row["views"] >= row["enrolling_views"] >= 2 * row["items"])
            require(row["owners"] <= row["batches50"] <= row["items"])
            require(set(row["ttl"]) == set(map(str, HOURS)))
            for hours in HOURS:
                ttl = row["ttl"][str(hours)]
                require(all(type(v) is int and v >= 0 for v in ttl.values()))
                require(
                    ttl["eager_shared_signup"] <= 1
                    and ttl["eager_owner_signup"] <= row["owners"]
                )
                require(
                    1
                    <= ttl["eager_shared"]
                    <= ttl["eager_owner"]
                    <= row["views"] + row["owners"]
                )
                require(row["visitors"] <= ttl["eager_owner"])
                require(
                    1
                    <= ttl["active_shared"]
                    <= ttl["active_owner"]
                    <= ttl["active_item"]
                )
                require(row["owners"] <= ttl["active_owner"] <= row["reads"])
            require(row["ttl"]["6"]["active_owner"] == row["reads"])
            require(row["ttl"]["720"]["eager_owner"] == row["visitors"])
            require(row["ttl"]["720"]["active_owner"] == row["owners"])


def load():
    require(digest(OUT) == PIN)
    data = json.loads(OUT.read_bytes(), object_pairs_hook=unique)
    check(data)
    return data


def report(data):
    for rate in RATES:
        trials = list(rows(data, rate))
        for date, row, c in trials:
            print(
                date,
                rate,
                {k: v for k, v in row.items() if k != "ttl"},
                "event/common budgets",
                [
                    [costs(c, 0, fallback=f, common=b)["budget"] for b in (False, True)]
                    for f in FALLBACKS
                ],
            )
        for k in calls(trials[0][1]):
            ds = [calls(row)[k] for _, row, c in trials]
            print(rate, k, sum(ds), end=" ")
            for f in FALLBACKS:
                for b in (False, True):
                    rs = [
                        costs(c, d, fallback=f, common=b)
                        for (_, _, c), d in zip(trials, ds, strict=True)
                    ]
                    print(sum(v["slack"] >= 0 for v in rs), end=" ")
            print()
        for key in ("inline", "public", "active_shared_24", "active_shared_168"):
            for f in FALLBACKS[:2]:
                print(rate, key, "quote fallback", f, limits(trials, key, f))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--electronics", type=Path)
    args = parser.parse_args()
    data = load()
    if args.electronics:
        require(build(args.electronics) == data)
    report(data)


if __name__ == "__main__":
    main()
