"""Shared device allocations; separate offline maximum with day and week limits."""

import json
from collections import defaultdict, deque

from . import catch_renew_bank_shop as lab

need = lab.need
PLAN = lab.ROOT / f"research/{lab.BASE}-pool-plan.ko.md"
PIN = "a37441cdec514280d983fa9ca03efdd289418159a36864e81e7d772adc65857b"
ARMS = ("spill", "all0", "all2", "all8")


def choose(public, mode, *, stock=True, daily=8, keep=False, reverse=False):
    """No cart or future history outside the evaluator."""
    need(mode in ARMS and daily in (8, 2))
    n = len(lab.SKUS)
    credit = [0] * n
    shared = 0
    prev = [lab.CAP] * n
    waiting = set()
    calls = 0
    for day, records in enumerate(public):
        need(len(records) == n)
        if day % 7 == 0:
            if mode == "spill":
                shared = min(2, shared + sum(c == 2 for c in credit))
                credit = [min(2, c + 1) for c in credit]
            else:
                shared = n + min(shared, int(mode[-1]))
        if not keep:
            waiting.clear()
        for i, (total, held) in enumerate(records):
            if total > lab.CAP or (stock and held):
                waiting.discard(i)
            elif prev[i] > lab.CAP:
                waiting.add(i)
            prev[i] = total
        selected = []
        for i in sorted(waiting, reverse=reverse):
            if len(selected) == daily:
                break
            if credit[i]:
                credit[i] -= 1
            elif shared:
                shared -= 1
            else:
                continue
            selected.append(i)
            calls += 1
            waiting.remove(i)
        need(calls + sum(credit) + shared <= n * (1 + day // 7))
        yield selected


def windows(days):
    """Ground truth. Each observed available day belongs to at most one episode."""
    previous = [lab.CAP] * len(lab.SKUS)
    opened = [None] * len(lab.SKUS)
    episodes = defaultdict(list)
    for t, row in enumerate(days):
        for i, (_, _, cart) in enumerate(row):
            if not cart:
                continue
            if cart <= lab.CAP:
                if previous[i] > lab.CAP:
                    opened[i] = t
                if opened[i] is not None:
                    episodes[(i, opened[i])].append(t)
            previous[i] = cart
    return episodes


def assess(days, mode, **opts):
    truth = windows(days)
    lookup = {(i, t): start for (i, start), ts in truth.items() for t in ts}
    public = ([(v, h) for v, h, _ in r] for r in days)
    hits = set()
    calls = late = peak = stale = refused = repeats = 0
    per_item = [0] * len(lab.SKUS)
    for t, paid in enumerate(choose(public, mode, **opts)):
        calls += len(paid)
        peak = max(peak, len(paid))
        for i in paid:
            per_item[i] += 1
            amount, _, cart = days[t][i]
            start = lookup.get((i, t))
            if not cart:
                refused += 1
            elif cart != amount:
                stale += 1
            elif start is None or (i, start) in hits:
                repeats += 1
            else:
                hits.add((i, start))
                late += start != t
    need(calls == len(hits) + stale + refused + repeats)
    return {
        "episodes": len(truth),
        "hit": len(hits),
        "later": late,
        "paid": calls,
        "refused": refused,
        "mismatch": stale,
        "repeats": repeats,
        "peak": peak,
        "coverage": len({i for i, _ in hits}),
        "most": max(per_item),
    }


def maximum(episodes, weeks, grant, carry, daily, keep):
    """Integral max flow. Weekly supply cannot flow backwards in the final allocation."""
    net = defaultdict(dict)

    def add(a, b, cap):
        net[a][b] = cap
        net[b][a] = 0

    for w in range(weeks):
        add("start", ("week", w), grant)
        if w:
            add(("week", w - 1), ("week", w), carry)
        for d in range(7 * w, 7 * w + 7):
            add(("week", w), ("day", d), daily)
    for i, ts in enumerate(episodes):
        add(("sale", i), "end", 1)
        for t in ts if keep else ts[:1]:
            add(("day", t), ("sale", i), 1)
    flow = 0
    while True:
        pending = deque(["start"])
        prev = {"start": None}
        while pending and "end" not in prev:
            a = pending.popleft()
            for b, cap in net[a].items():
                if cap and b not in prev:
                    prev[b] = a
                    pending.append(b)
        if "end" not in prev:
            return flow
        x = "end"
        while x != "start":
            y = prev[x]
            net[y][x] -= 1
            net[x][y] += 1
            x = y
        flow += 1


def compare(stores, step, mode, stock, daily, keep, reverse):
    combined = {}
    for store in stores:
        days = list(lab.panel(store, step))
        counts = assess(
            days, mode, stock=stock, daily=daily, keep=keep, reverse=reverse
        )
        if mode != "spill" and step == "settled":
            counts["upper"] = maximum(
                windows(days).values(), 4, 8, int(mode[-1]), daily, keep
            )
            need(counts["hit"] <= counts["upper"])
        for key, x in counts.items():
            prev = combined.get(key, 0)
            combined[key] = max(prev, x) if key in ("most", "peak") else prev + x
    return combined


def check(doc):
    need(lab.digest(PLAN) == PIN)
    lab.check(doc)
    return {
        (step, mode, stock, daily, keep, reverse): compare(
            doc["stores"], step, mode, stock, daily, keep, reverse
        )
        for step in lab.STEPS
        for mode in ARMS
        for stock in (False, True)
        for daily, keep in ((8, False), (2, False), (2, True))
        for reverse in (False, True)
    }


if __name__ == "__main__":
    need(lab.digest(lab.OUT) == lab.PIN)
    scores = check(json.loads(lab.OUT.read_bytes()))
    print(
        "stage policy stock daily keep reverse", *next(iter(scores.values())), "upper"
    )
    for key, result in scores.items():
        print(*key, *result.values())
