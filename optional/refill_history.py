"""Measure whole-feed recovery after a transient first cart failure."""

import argparse
import hashlib
import json
from collections import defaultdict
from statistics import median

from tools.sale_times import require, unique

from . import rejoin_history as base

prior = base.prior
OUT = base.OUT.with_name("refill-history.json")
PLAN = base.PLAN.with_name("refill-history-plan.ko.md")
PLAN_PIN = "5f00e06bc5d72edb6d0476f3542d8c62b399a2f5181234dad40220ed14072889"
PIN = "3c6c7a5e6a9ae18bd9fafd89f29c2cbaeec7d068bde930a507dada557858ded7"
DAYS = base.DAYS
SCHEDULES = {k: base.CASES[k] for k in ("always", "18-21", "odd", "even")}
RISKS = ("none", "item10", "group10", "all")
METHODS = ("all", "adjacent", "refill", "repeat")
COST = ("opens", "reopens", "messages", "rows", "bytes")
FIRST = base.meter.first


def selected(month, store, codes):
    def draw(key):
        text = f"refill/{month}/{store}/{key}"
        return int(hashlib.sha256(text.encode()).hexdigest(), 16) % 10 == 0

    return (
        0,
        sum(1 << i for i, code in enumerate(codes) if draw(code)),
        31 if draw(",".join(map(str, sorted(codes)))) else 0,
        31,
    )


def blank():
    def result():
        return {
            "first": 0,
            "ever": 0,
            "attempts": 0,
            "delayedDays": 0,
            "days": [0] * 14,
            "shared": [0] * 5,
            "separate": [0] * 5,
        }

    return {
        k: {
            "eligible": 0,
            "failed": 0,
            "possible": 0,
            "methods": {m: result() for m in METHODS},
        }
        for k in RISKS
    }


def calendar(middle, series):
    offers = [[] for _ in DAYS]
    eligible = []
    for item, (initial, prices) in enumerate(series):
        target, _, events = base.trace(middle, initial, prices)
        eligible.append(target)
        for day, size, buckets in events:
            offers[day].append((item, size, base.DOWN in buckets))
    return eligible, offers


def ledger(offers, online):
    """Prefix costs through each day. An extra opening replaces the normal packet."""
    full, base_cost, echo = [], [], []
    replacements = []
    base_masks = [0] * 5
    repeats = [0] * 5
    heads = online & ~(online << 1)
    for i, rows in enumerate(offers):
        bit = 1 << i
        all_rows = all_bytes = down_rows = down_bytes = again_rows = again_bytes = 0
        if online & bit:
            for j, size, down in rows:
                all_rows += 1
                all_bytes += size
                if heads & bit or down:
                    base_masks[j] |= bit
                    down_rows += 1
                    down_bytes += size
                if base_masks[j] & (bit | (bit >> 1)):
                    repeats[j] |= bit
                    again_rows += 1
                    again_bytes += size
        for stream, n, b in (
            (full, all_rows, all_bytes),
            (base_cost, down_rows, down_bytes),
            (echo, again_rows, again_bytes),
        ):
            opened, m, r, size = stream[-1] if stream else (0, 0, 0, 0)
            stream.append(
                (opened + bool(heads & bit), m + bool(n), r + n, size + b + 6 * bool(n))
            )
        extra = bool(all_rows) - bool(down_rows)
        replacements.append(
            (extra, all_rows - down_rows, all_bytes - down_bytes + 6 * extra)
        )
    return full, base_cost, echo, replacements, base_masks, repeats


def account(record, stream, results, failed, goals, extra, refresh):
    """The stream ends after the final still-open watch exits."""
    single = record["separate"]
    shared = record["shared"]
    merged = end = 0
    for day, goal, again in zip(results, goals, refresh, strict=True):
        if day:
            j = day.bit_length() - 1
            record["days"][j] += 1
            record["ever"] += 1
            record["first"] += day == goal
            record["delayedDays"] += day.bit_length() - goal.bit_length()
        else:
            j = 13
        end = max(end, j)
        n, m, r, b = stream[j]
        single[0] += n
        single[2] += m
        single[3] += r
        single[4] += b
        if again:
            merged |= again
            add(single, extra[again.bit_length() - 1])
    record["attempts"] += failed + sum(bool(x) for x in results)
    n, m, r, b = stream[end]
    shared[0] += n
    shared[2] += m
    shared[3] += r
    shared[4] += b
    while merged:
        add(shared, extra[merged.bit_length() - 1])
        merged ^= 1 << (merged.bit_length() - 1)


def add(bucket, cost):
    bucket[0] += 1
    bucket[1] += 1
    for i, n in enumerate(cost, 2):
        bucket[i] += n


def group(stats, calendar, risks, online, context=None):
    targets, offers = calendar
    full, down, echo, extra, normal, repeated = ledger(offers, online)
    visible = [t & online for t in targets]
    first = [FIRST(t) for t in visible]
    eligible = sum(bool(b) for b in first)
    require(all(not b or b & normal[i] for i, b in enumerate(first)))
    empty = (0,) * 5
    for name, mask in zip(RISKS, risks, strict=True):
        entry = stats[name]
        entry["eligible"] += eligible
        failed = 0
        goals, base_days, retry_days, repeat_days, refresh = [], [], [], [], []
        for i, b in enumerate(first):
            if not b or not mask & (1 << i):
                goals.append(b)
                base_days.append(b)
                retry_days.append(b)
                repeat_days.append(b)
                refresh.append(0)
                continue
            failed += 1
            later = visible[i] ^ b
            # Any next online day after a gap is already a full snapshot.
            again = (b << 1) & online
            refresh.append(again)
            goal = FIRST(later)
            found = FIRST(later & normal[i])
            goals.append(goal)
            base_days.append(found)
            # A shared connection adds peers' snapshots. Even this item's
            # own request alone must achieve the theoretical earliest day.
            retry_days.append(FIRST(later & (normal[i] | again)))
            repeat_days.append(FIRST(later & repeated[i]))
            if context and name == "item10" and goal and found != goal:
                examples, month, store, codes, middle, series = context
                key = "delayed" if found else "missed"
                if key not in examples:
                    initial, prices = series[i]
                    examples[key] = {
                        "month": month,
                        "store": store,
                        "item": codes[i],
                        "median": middle,
                        "initial": initial,
                        "prices": list(prices),
                        "failure": 15 + b.bit_length(),
                        "adjacent": 15 + found.bit_length() if found else None,
                        "refill": 15 + goal.bit_length(),
                    }
        require(goals == retry_days == repeat_days)
        entry["failed"] += failed
        entry["possible"] += sum(bool(g) for g in goals)
        records = entry["methods"]
        account(records["all"], full, goals, failed, goals, extra, empty)
        account(records["adjacent"], down, base_days, failed, goals, extra, empty)
        account(records["refill"], down, retry_days, failed, goals, extra, refresh)
        account(records["repeat"], echo, repeat_days, failed, goals, extra, empty)
    return [list(full[-1][1:]), list(down[-1][1:])]


def measure(month, catalog, days, examples):
    values = defaultdict(list)
    for k, v in days[0].items():
        values[catalog[k][0]].append(v)
    medians = {s: int(median(v)) for s, v in values.items()}
    cases = {k: blank() for k in SCHEDULES}
    uncut = {k: {"all": [0] * 3, "adjacent": [0] * 3} for k in SCHEDULES}
    groups = 0
    for batch in prior.wake.carry.groups.assign(month, catalog, days[0]):
        store = catalog[batch[0][0]][0]
        require(len(batch) == 5 and all(catalog[k][0] == store for k, _ in batch))
        groups += 1
        middle = medians[store]
        codes = [catalog[k][1] for k, _ in batch]
        series = [(days[0][k], tuple(d.get(k) for d in days[1:])) for k, _ in batch]
        tape = calendar(middle, series)
        masks = selected(month, store, codes)
        for key, online in SCHEDULES.items():
            context = (
                (examples, month, store, codes, middle, series)
                if key == "always"
                else None
            )
            costs = group(cases[key], tape, masks, online, context)
            for name, row in zip(("all", "adjacent"), costs, strict=True):
                for i, n in enumerate(row):
                    uncut[key][name][i] += n
    base.trace.cache_clear()
    return {"groups": groups, "cases": cases, "uncut": uncut}


def build():
    months, examples = {}, {}
    for month in sorted(prior.wake.SOURCES):
        item = measure(month, *prior.wake.load(month), examples)
        months[month] = item
        print(month, item["cases"]["always"]["item10"]["possible"], flush=True)
    return {
        "plan": PLAN_PIN,
        "prior": base.PIN,
        "sources": prior.wake.SOURCES,
        "costFields": list(COST),
        "daysOnline": SCHEDULES,
        "months": months,
        "total": prior.combine(list(months.values())),
        "examples": examples,
    }


def verify(data):
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == data["plan"] == PLAN_PIN)
    require(
        hashlib.sha256(base.OUT.read_bytes()).hexdigest() == data["prior"] == base.PIN
    )
    require(
        data["sources"] == prior.wake.SOURCES
        and set(data["months"]) == set(prior.wake.SOURCES)
    )
    require(data["costFields"] == list(COST) and data["daysOnline"] == SCHEDULES)
    require(data["total"] == prior.combine(list(data["months"].values())))
    old = json.loads(base.OUT.read_bytes(), object_pairs_hook=unique)
    for month, item in data["months"].items():
        ref = old["months"][month]
        require(
            item["groups"] == ref["groups"] and set(item["cases"]) == set(SCHEDULES)
        )
        for schedule, risks in item["cases"].items():
            prev = ref["cases"][schedule]
            for k in ("all", "adjacent"):
                require(item["uncut"][schedule][k] == prev[k][2:])
            require(set(risks) == set(RISKS))
            for name, values in risks.items():
                n, f, p = values["eligible"], values["failed"], values["possible"]
                require(n == prev["all"][0] and 0 <= f <= n and n - f <= p <= n)
                require((name != "none" or f == 0) and (name != "all" or f == n))
                arms = values["methods"]
                require(set(arms) == set(METHODS))
                for k, r in arms.items():
                    a, e = r["first"], r["ever"]
                    require(
                        n - f <= a <= e <= p
                        and len(r["days"]) == 14
                        and sum(r["days"]) == e
                    )
                    require(r["attempts"] == f + e <= 2 * n)
                    require(e - a <= r["delayedDays"] <= 13 * (e - a))
                    if k != "adjacent" or schedule in ("odd", "even"):
                        require(a == e == p and r["days"] == arms["all"]["days"])
                    for field in ("shared", "separate"):
                        o, h, m, q, b = r[field]
                        require(0 <= h <= min(o, f) and (k == "refill" or not h))
                        require(
                            m <= q <= 5 * m and 6 * m + 8 * q <= b <= 6 * m + 30 * q
                        )
                    require(r["shared"][1] <= r["separate"][1])
                    if k == "refill" and not f:
                        require(r == arms["adjacent"])
                    require(
                        all(
                            not count or SCHEDULES[schedule] & (1 << i)
                            for i, count in enumerate(r["days"])
                        )
                    )
                    if schedule in ("odd", "even"):
                        require(r == arms["all"])
                    if k in ("all", "adjacent"):
                        require(
                            all(
                                a <= b
                                for a, b in zip(
                                    r["shared"][2:],
                                    item["uncut"][schedule][k],
                                    strict=True,
                                )
                            )
                        )
                    if k in ("refill", "repeat"):
                        for field in ("shared", "separate"):
                            actual = r[field]
                            daily = arms["all"][field]
                            require(
                                actual[0] - actual[1] == daily[0]
                                and all(
                                    x <= y
                                    for x, y in zip(actual[2:], daily[2:], strict=True)
                                )
                            )
    require(set(data["examples"]) == {"missed", "delayed"})
    for key, example in data["examples"].items():
        require(selected(example["month"], example["store"], [example["item"]])[1] == 1)
        target, _, events = base.trace(
            example["median"], example["initial"], tuple(example["prices"])
        )
        first = FIRST(target)
        later = target ^ first
        ordinary = FIRST(later & sum(1 << i for i, _, ks in events if base.DOWN in ks))
        require(first and later and FIRST(later) == first << 1)
        require((key == "delayed") == bool(ordinary))
        require(
            example["failure"] == first.bit_length() + 15
            and example["refill"] == first.bit_length() + 16
        )
        require(
            example["adjacent"] == (ordinary.bit_length() + 15 if ordinary else None)
        )
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--record", action="store_true")
    mode.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.record:
        content = base.encode(verify(build()))
        with OUT.open("xb") as f:
            f.write(content)
    raw = OUT.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    require(args.record or digest == PIN)
    data = verify(json.loads(raw, object_pairs_hook=unique))
    if args.replay:
        require(base.encode(build()) == raw)
    print("Refill", digest, data["total"]["groups"])


if __name__ == "__main__":
    main()
