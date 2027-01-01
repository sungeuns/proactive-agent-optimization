"""Replay the first connected shopping opportunity after one or more gaps."""

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from functools import lru_cache
from statistics import median

from tools.sale_times import require, unique

from . import meter_history as meter

prior = meter.prior
OUT = meter.OUT.with_name("rejoin-history.json")
PLAN = meter.PLAN.with_name("rejoin-history-plan.ko.md")
PLAN_PIN = "0b81435a80ef3003901f26527cc0295788a35a1df5578590d8158589be8c1b03"
PIN = "492f0c69db6d3aa7bc2b9bfda3cff0a8eb3c362a27441d3ac6c49f470bfb158b"
DAYS = meter.DAYS
FULL = (1 << len(DAYS)) - 1
GAPS = {
    f"{a}-{b}": FULL ^ (((1 << (b - a + 1)) - 1) << (a - 16))
    for a in DAYS
    for b in DAYS
    if a <= b
}
CASES = {
    "always": FULL,
    **GAPS,
    "odd": sum(1 << i for i in range(1, 14, 2)),
    "even": sum(1 << i for i in range(0, 14, 2)),
    "twice": GAPS["18-19"] & GAPS["24-25"],
    "rest": sum(1 << i for i in range(14) if (i + 1) % 3),
}
METHODS = ("all", "lifetime", "snapshot", "adjacent", "changes", "session")
FIELDS = ("first", "ever", "messages", "rows", "bytes")
# Per-day publication classes. Slots from 4 onward index the current connection's start.
ALL, TWO, DOWN, CHANGE, START = range(5)


@lru_cache(maxsize=65536)
def trace(middle, initial, values):
    """Cache each item's reusable calendar, independently of any reader's gaps."""
    history = []
    previous = None
    events = []
    target = delivered = 0
    for i, (day, p) in enumerate(zip(DAYS, values, strict=True)):
        if p is None or p >= initial:
            previous = None
            continue
        fee, threshold = prior.rate(middle, day, True)
        t = p + fee * (p < threshold)
        older = [j for j, a, b in history if a <= p and b <= t]
        # Current quote belongs on a session frontier exactly if the connection
        # started after the latest observation no worse on either axis.
        gate = older[-1] + 1 if older else 0
        buckets = [ALL]
        if len(older) < 2:
            buckets.append(TWO)
            delivered |= 1 << i
        if previous is None or p < previous[0] or t < previous[1]:
            buckets.append(DOWN)
        if previous != (p, t):
            buckets.append(CHANGE)
        buckets.extend(range(START + gate, START + i + 1))
        if 10 * p <= 9 * initial and 10 * t <= 9 * initial:
            # If this quote could be omitted, a prior qualifying quote must
            # already have existed within that same continuous connection.
            if gate:
                require(target & (1 << (gate - 1)))
            if DOWN not in buckets:
                require(target & (1 << (i - 1)))
            target |= 1 << i
        # [k,p,t] plus its comma, k is one digit. Charge the wrapper once below.
        events.append((i, 6 + len(str(p)) + len(str(t)), tuple(buckets)))
        history.append((i, p, t))
        previous = (p, t)
    return target, target & delivered, tuple(events)


def empty_costs():
    return [[[0, 0, 0] for _ in range(START + i + 1)] for i in range(14)]


def add_group(costs, counts, middle, series):
    # A shared packet exists for each distinct day and publication class.
    seen = set()
    for initial, prices in series:
        target, offered, events = trace(middle, initial, prices)
        if target:
            # Project the emitted rows onto the eligible dates for this item.
            # Bit s on date i means our packet contains the row if the
            # current uninterrupted connection began on date s.
            down = changed = 0
            allowed = [0] * len(DAYS)
            for i, _, buckets in events:
                if not target & (1 << i):
                    continue
                if DOWN in buckets:
                    down |= 1 << i
                if CHANGE in buckets:
                    changed |= 1 << i
                allowed[i] = sum(1 << (k - START) for k in buckets if k >= START)
            counts[target, offered, down, changed, tuple(allowed)] += 1
        for i, size, buckets in events:
            for k in buckets:
                entry = costs[i][k]
                entry[1] += 1
                entry[2] += size
                if (i, k) not in seen:
                    seen.add((i, k))
                    entry[0] += 1
                    # [dd,[...]] is seven bytes, minus one trailing comma.
                    entry[2] += 6


def evaluate(costs, counts, online):
    heads = online & ~(online << 1)
    eligible = hit = ever = with_head = later = 0
    down_hits = changed_hits = session_hits = 0
    for (target, offered, down, changed, allowed), n in counts.items():
        first = meter.first(target & online)
        if not first:
            continue
        eligible += n
        if first & (heads | down):
            down_hits += n
        if first & (heads | changed):
            changed_hits += n
        i = first.bit_length() - 1
        start = (heads & ((first << 1) - 1)).bit_length() - 1
        if allowed[i] & (1 << start):
            session_hits += n
        if first & offered:
            hit += n
        if online & offered:
            ever += n
        if first & (offered | heads):
            with_head += n
        if online & (offered | (heads & target)):
            later += n
    # Check the actual first-day selections for every calendar. If successful
    # on the first eligible day, the eventual count is also determined.
    require(eligible == down_hits == changed_hits == session_hits)
    result = {k: [0, 0, 0, 0, 0] for k in METHODS}
    for k, hits in (
        ("all", eligible),
        ("adjacent", down_hits),
        ("changes", changed_hits),
        ("session", session_hits),
    ):
        result[k][:2] = [hits, hits]
    result["lifetime"][:2] = [hit, ever]
    result["snapshot"][:2] = [with_head, later]
    start = 0
    for i, ledger in enumerate(costs):
        if not online & (1 << i):
            continue
        if heads & (1 << i):
            start = i
        classes = (ALL, TWO, TWO, DOWN, CHANGE, START + start)
        if i == start:
            classes = (ALL, TWO, ALL, ALL, ALL, START + start)
        for key, k in zip(METHODS, classes, strict=True):
            row = result[key]
            messages, rows, size = ledger[k]
            row[2] += messages
            row[3] += rows
            row[4] += size
    return result


def measure(month, catalog, days):
    require(len(days) == 15)
    prices = defaultdict(list)
    for i, p in days[0].items():
        prices[catalog[i][0]].append(p)
    mid = {store: int(median(values)) for store, values in prices.items()}
    costs, counts = empty_costs(), Counter()
    groups = 0
    for batch in prior.wake.carry.groups.assign(month, catalog, days[0]):
        store = catalog[batch[0][0]][0]
        require(len(batch) == 5 and all(catalog[i][0] == store for i, _ in batch))
        series = [(days[0][i], tuple(d.get(i) for d in days[1:])) for i, _ in batch]
        add_group(costs, counts, mid[store], series)
        groups += 1
    trace.cache_clear()
    cases = {k: evaluate(costs, counts, online) for k, online in CASES.items()}
    return {"groups": groups, "cases": cases}


def build():
    months = {}
    for month in sorted(prior.wake.SOURCES):
        months[month] = measure(month, *prior.wake.load(month))
        print(month, months[month]["cases"]["18-21"]["snapshot"], flush=True)
    total = prior.combine(list(months.values()))
    return {
        "plan": PLAN_PIN,
        "meter": meter.PIN,
        "frontier": prior.PIN,
        "sources": prior.wake.SOURCES,
        "daysOnline": CASES,
        "fields": list(FIELDS),
        "months": months,
        "total": total,
        "single": prior.combine([total["cases"][k] for k in GAPS]),
    }


def verify(data):
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == data["plan"] == PLAN_PIN)
    require(data["daysOnline"] == CASES and data["fields"] == list(FIELDS))
    require(data["sources"] == prior.wake.SOURCES)
    require(set(data["months"]) == set(prior.wake.SOURCES))
    for name, ref in (("meter", meter), ("frontier", prior)):
        require(
            hashlib.sha256(ref.OUT.read_bytes()).hexdigest() == data[name] == ref.PIN
        )
    register = json.loads(meter.OUT.read_bytes(), object_pairs_hook=unique)["months"]
    base = json.loads(prior.OUT.read_bytes(), object_pairs_hook=unique)["months"]
    require(data["total"] == prior.combine(list(data["months"].values())))
    require(data["single"] == prior.combine([data["total"]["cases"][k] for k in GAPS]))
    for month, item in data["months"].items():
        groups, cases = item["groups"], item["cases"]
        prev = base[month]["reduced"]
        require(groups == register[month]["groups"] == prev["groups"])
        require(set(cases) == set(CASES))
        for k, name in (("all", "below"), ("lifetime", "pair2"), ("session", "pair")):
            ref = prev["now"][name]
            first = register[month]["cases"]["tight"]["eligible"]
            require(first == ref["total90"][0])
            require(
                cases["always"][k][:4] == [first, first, ref["messages"], ref["rows"]]
            )
        for key, arms in cases.items():
            require(set(arms) == set(METHODS))
            eligible = arms["all"][0]
            require(eligible <= cases["always"]["all"][0] <= groups * 5)
            for k, row in arms.items():
                require(
                    len(row) == len(FIELDS)
                    and all(type(v) is int and v >= 0 for v in row)
                )
                first, ever, msgs, rows, size = row
                require(first <= ever <= eligible and ever <= rows)
                require(
                    msgs <= groups * CASES[key].bit_count() and msgs <= rows <= 5 * msgs
                )
                require(6 * msgs + 8 * rows <= size <= 6 * msgs + 30 * rows)
                if k not in ("lifetime", "snapshot"):
                    require(first == ever == eligible)
            for k in (0, 1):
                require(arms["lifetime"][k] <= arms["snapshot"][k])
            for k in (2, 3, 4):
                require(arms["lifetime"][k] <= arms["snapshot"][k] <= arms["all"][k])
                require(
                    arms["session"][k]
                    <= arms["adjacent"][k]
                    <= arms["changes"][k]
                    <= arms["all"][k]
                )
    return data


def encode(data):
    return (json.dumps(data, sort_keys=True, separators=(",", ":")) + "\n").encode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--record", action="store_true")
    mode.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.record:
        content = encode(verify(build()))
        with OUT.open("xb") as f:
            f.write(content)
    raw = OUT.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    require(args.record or digest == PIN)
    data = verify(json.loads(raw, object_pairs_hook=unique))
    if args.replay:
        require(encode(build()) == raw)
    print("Rejoin", digest, data["total"]["groups"])


if __name__ == "__main__":
    main()
