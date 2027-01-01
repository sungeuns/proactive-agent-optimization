"""Causal handling of price notices with uncertain daily observation coverage."""

import argparse
import json
from collections import Counter
from datetime import date
from pathlib import Path

from . import catch_renew_bank as bank
from . import catch_renew_bank_sync_follow as retry

ROOT = bank.ROOT
PLAN = ROOT / "research/catch-renew-chain-delay-plan.ko.md"
PLAN_HASH = "b6b781089ad04e58823546eac857ddbfd92d6e7fb9e4556ef93bb45355e36a9d"
RESULT = ROOT / "results/measured/catch-renew-chain-delay.json"
PIN = "3afc7fea97abcc00daa679f0a2947bcf076a8d12f911cdf54d0afecfcf2c831a"
YEARS = (2024, 2025, 2026)
BASE = ("weekly", "two", "repair", "either")
AFTER = ("any", "mask", "plus")
BEFORE = ("registered", "origin", "next", "next_one")
ARMS = BASE + AFTER + BEFORE
CATEGORIES = ("low", "high", "gap_low", "gap_high", "gap_end", "last")
METRICS = (
    "hits",
    "checks",
    "missing",
    "same",
    "exact",
    "first",
    "advance",
    "proactive",
    "gain",
    "lost",
    "gain_two",
    "lost_two",
    "max_daily",
    "max_week",
)


def need(test):
    if not test:
        raise ValueError("price chronology or reference mismatch")


def classify(a, d):
    if d + 1 == len(a):
        return "last"
    for j in range(d + 1, len(a)):
        if a[j] > 0:
            return ("" if j == d + 1 else "gap_") + ("low" if a[j] == 1 else "high")
    return "gap_end"


def records(values, offset):
    """A seven-bit mask relative to the first day after enrollment."""
    prev = values[offset - 1]
    seen = [-100] * 7
    for day in range(max(0, offset - 20), len(values)):
        price = values[day]
        if price <= 0:
            continue
        t = day - offset
        seen[t % 7] = t
        if t >= 0 and prev != price:
            mask = sum(1 << i for i, last in enumerate(seen) if t - last < 21)
            yield t, prev, price, mask
        if t >= 0:
            prev = price


def observe(a, events, cap, mode, *, max_leads=100, weekdays="seen"):
    """events yields (arrival, origin, prev, price, coverage), never future events."""
    need(mode in AFTER + BEFORE)
    n = len(a)
    pending = high = None
    mask = 0
    last_checked = -1
    used = []
    balance = 0
    forecast = mode in BEFORE
    leads = 0
    need(weekdays in ("seen", "origin", "either", "try"))
    for t in range(n):
        if t % 7 == 0:
            in_week = False
            if t + 7 <= n:
                balance = min(2, balance + 1)
        if t in events:
            stamp, prev, price, m = events[t]
            need(0 <= stamp <= t)
            if stamp > last_checked:
                mask = m
                if price <= cap < prev:
                    pending = stamp if (balance or stamp < t) else None
                    high = None
                elif forecast and prev <= cap < price:
                    high = stamp if t > stamp else None
                    leads = 0
                    pending = None
        if not balance:
            continue
        wanted = None
        today = t % 7
        if pending is not None:
            if t > pending + 22:
                pending = None
                continue
            if t > pending:
                if weekdays == "seen":
                    eligible = (
                        mode == "any"
                        or mask & (1 << today)
                        or (mode == "plus" and today == 6)
                    )
                else:
                    eligible = (
                        (t - pending) % 7 == 0
                        or (weekdays != "origin" and today == 6)
                        or (weekdays == "try" and t == pending + 1)
                    )
                if not eligible:
                    continue
            wanted = pending
        elif high is not None and not in_week and leads < max_leads:
            if balance < 2 and mode != "next_one":
                continue
            if mode == "registered" and today != 6:
                continue
            if mode == "origin" and (t - high) % 7:
                continue
            if mode.startswith("next") and not mask & (1 << today):
                continue
        else:
            continue
        if wanted is None:
            leads += 1
        used.append((t, wanted))
        in_week = True
        balance -= 1
        if a[t] > 0:
            pending = None
            last_checked = t
            if a[t] <= cap:
                high = None
    return used


def policy(a, changes, cap, lag):
    events = [(t + lag, t) for t, p, v, m in changes if v <= cap < p]
    for arm in BASE[:3]:
        limit, tail, rule, _ = bank.MODES[arm]
        yield arm, bank.visits(len(a), events, limit, tail, rule)
    yield "either", retry.paid(a, events, "either", 21)
    for arms in (AFTER, BEFORE):
        incoming = {
            t + lag: (t, p, v, m)
            for t, p, v, m in changes
            if v <= cap < p or arms == BEFORE
        }
        for arm in arms:
            yield arm, observe(a, incoming, cap, arm) if incoming else []


def weekday_mask(mask, weekday):
    """Encode on the wire in an enrollment-independent, Monday-first calendar."""
    return ((mask << weekday) | (mask >> (7 - weekday))) & 127


def replay(panel, dates):
    stats = {
        s: {k: Counter(dict.fromkeys(METRICS, 0)) for k in ARMS}
        for s in ("now", "late")
    }
    loads = {s: {k: [0] * len(dates) for k in ARMS} for s in stats}
    groups = Counter(dict.fromkeys(CATEGORIES, 0))
    groups_missed = groups.copy()
    costs = Counter(pairs=0, changes=0, base=0, with_mask=0, all_mask=0, all_plain=0)
    start_date = date.fromisoformat(str(dates[0])).weekday()
    for key, prices in panel.items():
        start = next((i for i, x in enumerate(prices) if x > 0), None)
        if start is None:
            continue
        cap = prices[start] * 95 // 100
        mark = next(
            (i for i in range(start + 7, len(prices), 7) if 0 < prices[i] <= cap), None
        )
        if mark is None:
            continue
        offset = mark + 1
        a = prices[offset:]
        truth, _, episodes = bank.trace(a, prices[mark], cap)
        changes = list(records(prices, offset))
        groups_per_event = []
        day0 = set()
        signs = [-1 if v <= 0 else 1 if v <= cap else 2 for v in a]
        for t, p, v, m in changes:
            fields = (*key, dates[offset + t], p, v)
            amount = bank.wire(*fields, weekday_mask(m, (start_date + offset) % 7))
            costs["all_plain"] += bank.wire(*fields)
            costs["changes"] += 1
            costs["all_mask"] += amount
            if v < p:
                costs["pairs"] += 1
                costs["base"] += bank.wire(*fields)
                costs["with_mask"] += amount
            if v <= cap < p:
                day0.add(t)
                category = classify(signs, t)
                groups[category] += 1
                groups_per_event.append(category)
        need(len(groups_per_event) == episodes)
        for lag, scenario in enumerate(stats):
            schedule = dict(policy(a, changes, cap, lag))
            repair = bank.evaluate(a, truth, schedule["repair"])[0]
            two = bank.evaluate(a, truth, schedule["two"])[0]
            if lag:
                for i, category in enumerate(groups_per_event):
                    if not two & (1 << i):
                        groups_missed[category] += 1
            for name, paid in schedule.items():
                hit, _, _, same, exact, peak, _ = bank.evaluate(a, truth, paid)
                need(peak <= 2 and len(paid) <= len(a) // 7)
                row = stats[scenario][name]
                row["hits"] += hit.bit_count()
                row["checks"] += len(paid)
                row["same"] += same.bit_count()
                row["exact"] += exact.bit_count()
                row["gain"] += (hit & ~repair).bit_count()
                row["lost"] += (repair & ~hit).bit_count()
                row["gain_two"] += (hit & ~two).bit_count()
                row["lost_two"] += (two & ~hit).bit_count()
                row["max_week"] = max(row["max_week"], peak)
                load = loads[scenario][name]
                advanced = 0
                for t, origin in paid:
                    if a[t] <= 0:
                        row["missing"] += 1
                    if t in day0:
                        row["first"] += 1
                    if origin is None:
                        row["proactive"] += 1
                        advanced |= truth[t]
                    load[offset + t] += 1
                row["advance"] += advanced.bit_count()
    for scenario, rows in stats.items():
        for k, row in rows.items():
            row["max_daily"] = max(loads[scenario][k])
    return {
        "classification": groups,
        "missed": groups_missed,
        "cost": costs,
        "results": stats,
    }


def collect(cache, year):
    panel, dates, meta, _ = bank.read(cache, year, 3)
    return {"meta": meta, **replay(panel, dates)}


def verify(doc):
    need(doc["plan"] == bank.digest(PLAN) == PLAN_HASH)
    need(set(doc["data"]) == set(map(str, YEARS)))
    ref = bank.verified()["data"]
    need(bank.digest(retry.RESULT) == retry.PIN)
    follow = json.loads(retry.RESULT.read_bytes())
    for year, section in doc["data"].items():
        old = ref[year + "Q3"]
        need(section["meta"] == old["meta"])
        cost = section["cost"]
        need(
            cost["pairs"] == old["counts"]["drops"]
            and cost["base"] == sum(old["costs"]["pair"])
        )
        need(cost["base"] < cost["with_mask"] <= cost["all_mask"])
        total = old["counts"]["episodes"]
        need(
            set(section["classification"]) == set(section["missed"]) == set(CATEGORIES)
        )
        need(sum(section["classification"].values()) == total)
        for name in CATEGORIES:
            need(0 <= section["missed"][name] <= section["classification"][name])
        need(
            sum(section["missed"].values())
            == total - old["results"]["late"]["two"]["hit"]
        )
        need(set(section["results"]) == {"now", "late"})
        for scenario, rows in section["results"].items():
            need(set(rows) == set(ARMS))
            for name, row in rows.items():
                need(
                    set(row) == set(METRICS)
                    and all(type(x) is int and x >= 0 for x in row.values())
                )
                need(
                    row["hits"]
                    == rows["repair"]["hits"] + row["gain"] - row["lost"]
                    == rows["two"]["hits"] + row["gain_two"] - row["lost_two"]
                )
                need(row["exact"] <= row["same"] <= row["hits"] <= total)
                need(
                    row["first"]
                    <= row["hits"]
                    <= row["checks"] - row["missing"]
                    <= row["checks"]
                    <= old["counts"]["grants"]
                )
                need(
                    row["advance"] <= row["proactive"] <= row["checks"]
                    and row["max_week"] <= 2
                )
                if name in BASE[:3]:
                    base = old["results"][scenario][name]
                    for key in ("hits", "checks", "same", "exact", "max_daily"):
                        need(
                            row[key]
                            == base[
                                "hit"
                                if key == "hits"
                                else "days_max"
                                if key == "max_daily"
                                else key
                            ]
                        )
                if name == "either" and year in follow:
                    past = follow[year]["runs"][scenario]["either_21"]
                    need(row["hits"] == past["hit"] and row["checks"] == past["checks"])
                if scenario == "now" and name not in BASE:
                    need(row == rows["two"])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--replay", action="store_true")
    parser.add_argument("--cache", type=Path, default=bank.CACHE)
    args = parser.parse_args()
    need(bank.digest(RESULT) == PIN)
    doc = json.loads(RESULT.read_bytes())
    verify(doc)
    for year in YEARS:
        section = doc["data"][str(year)]
        if args.replay:
            need(section == collect(args.cache, year))
        print(year, {k: v["hits"] for k, v in section["results"]["late"].items()})


if __name__ == "__main__":
    main()
