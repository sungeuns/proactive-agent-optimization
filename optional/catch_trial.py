"""Offline paired, merchant-grouped retail simulation. Never persist raw panels."""

import sys
from collections import Counter, defaultdict
from pathlib import Path

from tools import offerwatch_catch as wire

from . import catch_totals as retail
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

FILE = ROOT / "results/measured/catch.json"
PLAN = ROOT / "research/catch-plan.ko.md"
PLAN_SHA = "d7e5cbb7c2e5e2cdc395eaff9d626f0dd0ad620a837fe52edb6033dce441cb4a"
EVENTS = ("instant", "repeat", "bundle")
METHODS = ("hourly", "periodic", "history", *EVENTS, "matched")


def sources():
    need(digest(PLAN.read_bytes()) == PLAN_SHA)
    return retail.sources() | {
        "plan": PLAN_SHA,
        "wire": digest(Path(wire.__file__).read_bytes()),
        "trial": digest(Path(__file__).read_bytes()),
        "changes": "Aggregates of hypothetical scheduled and event-driven checks with simulated outages, no dispatch.",
    }


def schedules(size):
    yield "online", frozenset()
    for width in [1, 2]:
        for phase in range(width * 4):
            yield (
                f"loss{width}_{phase}",
                frozenset(
                    i for i in range(2, size) if (i - phase) % (4 * width) < width
                ),
            )


def evenly(size, count):
    need(0 <= count <= size - 2)
    return [1 + j * (size - 2) // count for j in range(1, count + 1)]


def evidence(prices, cap):
    """Key each event by the actual hour it became eligible, not the check time."""
    active, entries = [0] * len(prices), []
    instant, repeat = {}, {}
    for t in range(2, len(prices)):
        a, b, c = prices[t - 2] if t > 2 else 0, prices[t - 1], prices[t]
        if 0 < c <= cap:
            if b > cap:
                entries.append(t)
                active[t] = t
            else:
                active[t] = active[t - 1]
        if b > c > 0:
            instant[t] = [b, c]
        seq = wire.window(a, b, c)
        if seq:
            repeat[t] = seq
    return entries, active, instant, repeat


def scheduled(prices, cap, active, slots, off, history):
    found = []
    bad = 0
    last = 1
    for t in slots:
        if t <= 1 or t in off:
            continue
        if history:
            # A 3-slot history can prove only the final two transitions.
            if active[t] > max(t - 2, last):
                found.append(active[t])
        elif prices[last] > cap and 0 < prices[t] <= cap:
            if active[t] > last:
                found.append(active[t])
            else:
                bad += 1
        last = t
    return found, bad, len(slots)


def signal(signals, cap, off, allow=None):
    found = []
    seen = 1
    sent = 0
    for t, seq in signals.items():
        if allow is not None and t not in allow:
            continue
        sent += 1
        if t not in off:
            outcome = wire.crossing(seq, t, cap, seen)
            if outcome:
                seen = outcome[0]
                found.append(seen)
    return found, 0, sent


def compare(prices, cap, off, proof, shop_drops, matched):
    _, active, instant, repeat = proof
    odd = range(1, len(prices), 2)
    return {
        "hourly": scheduled(prices, cap, active, range(1, len(prices)), off, False),
        "periodic": scheduled(prices, cap, active, odd, off, False),
        "history": scheduled(prices, cap, active, odd, off, True),
        "instant": signal(instant, cap, off),
        "repeat": signal(repeat, cap, off),
        "bundle": signal(repeat, cap, off, shop_drops),
        "matched": scheduled(prices, cap, active, matched, off, True),
    }


def score(prices, cap, off):
    """Single-product reference for the offline page."""
    proof = evidence(prices, cap)
    out = compare(
        prices, cap, set(off), proof, proof[2], evenly(len(prices), len(proof[3]))
    )
    return {
        "target": proof[0],
        **{
            key: {"valid": ids, "unsupported": bad, "sent": sent}
            for key, (ids, bad, sent) in out.items()
        },
    }


def price_packets(rows, proofs, fees):
    """Encode and re-read all public event bodies. No delivery outcome input."""
    labels = [f"P{k:05d}" for k in range(len(rows))]
    need(len(rows) <= wire.SKUS)
    indexed = {}
    for name, index in (("instant", 2), ("repeat", 3)):
        channel = defaultdict(list)
        for sku, proof in zip(labels, proofs, strict=True):
            for t, seq in proof[index].items():
                channel[t].append([sku, seq])
        indexed[name] = channel
    indexed["bundle"] = {t: indexed["repeat"][t] for t in indexed["instant"]}
    for name in EVENTS:
        channel = indexed[name]
        fees[name]["packets"] += len(channel)
        fees[name]["publishing_shops"] += bool(channel)
        for t, items in channel.items():
            raw = wire.encode([wire.VERSION, "Store", t, items])
            parsed = wire.parse(raw, "Store", t)
            exact(parsed, dict(items))
            fees[name]["rows"] += len(items)
            fees[name]["bytes"] += len(raw)
    return set(indexed["instant"]), len(indexed["repeat"])


def collect_shop(rows, fees, results, patterns, size):
    proofs = [evidence(p, c) for c, p in rows]
    drops, n = price_packets(rows, proofs, fees)
    matched = evenly(size, n)
    for name, count in (
        ("hourly", size - 1),
        ("periodic", size // 2),
        ("history", size // 2),
        ("matched", n),
    ):
        fees[name]["packets"] += count
        fees[name]["rows"] += count * len(rows)
    targets = sum(len(q[0]) for q in proofs)
    # Diagnostics only. The merchant does not know which shops have targets.
    if targets:
        for name, count in (
            ("instant", len(drops)),
            ("bundle", len(drops)),
            ("repeat", n),
            ("matched", n),
            ("hourly", size - 1),
            ("periodic", size // 2),
            ("history", size // 2),
        ):
            fees[name]["at_eligible_shops"] += count
    for label, off in patterns:
        summary = results[label]
        summary["target"] += targets
        summary["eligible_shops"] += int(bool(targets))
        shops = set()
        for (cap, prices), proof in zip(rows, proofs, strict=True):
            entries, active, instant, _ = proof
            # A flat/all-missing trace contributes to scheduled costs. Without
            # true entries, apparent crossings across gaps can still be wrong.
            tests = compare(prices, cap, off, proof, drops, matched)
            for arm, (found, bad, _) in tests.items():
                summary[arm]["valid"] += len(found)
                summary[arm]["unsupported"] += bad
                if found:
                    shops.add(arm)
                    need(found == sorted(set(found)) and set(found) <= set(entries))
            if not entries:
                continue
            now = set(tests["instant"][0])
            rescued = set(tests["repeat"][0]) - now
            extra = set(tests["bundle"][0]) - now
            need(extra <= rescued and now == set(entries) - off)
            need(now <= set(tests["bundle"][0]) <= set(tests["repeat"][0]))
            summary["rescued"] += len(rescued)
            summary["bundled"] += len(extra)
            for t in entries:
                lasts = t + 1 < size and active[t + 1] == t
                if not lasts:
                    summary["short_or_final"] += 1
                if t in off:
                    if not lasts:
                        reason = "ended_or_final"
                    elif t + 1 in off:
                        reason = "offline_again"
                    else:
                        reason = "recovered"
                    summary[reason] += 1
                    need((reason == "recovered") == (t in rescued))
                    if t in extra and t + 1 not in instant:
                        summary["other_product"] += 1
        for arm in METHODS:
            summary[arm]["shops"] += int(arm in shops)


COUNTS = (
    "target",
    "eligible_shops",
    "short_or_final",
    "rescued",
    "bundled",
    "ended_or_final",
    "offline_again",
    "recovered",
    "other_product",
)


def aggregate(shops, size=168):
    patterns = list(schedules(size))
    fees = {name: Counter() for name in METHODS}
    results = {
        label: dict.fromkeys(COUNTS, 0) | {name: Counter() for name in METHODS}
        for label, _ in patterns
    }
    for rows in shops:
        need(rows and all(len(p) == size for _, p in rows))
        collect_shop(rows, fees, results, patterns, size)
    return {"fees": fees, "results": results}


def collect():
    origin = sources()
    panels = {}
    for year in retail.MEMBERS:
        meta, shops = retail.load(year)
        panels[str(year)] = {"meta": meta, **aggregate(shops)}
        del shops
    exact(origin, sources())
    return {"sources": origin, "panels": panels}


if __name__ == "__main__":
    need(sys.argv[1:] == ["--measure"])
    raw = canonical(collect())
    with FILE.open("xb") as f:
        f.write(raw)
    print(digest(raw))
