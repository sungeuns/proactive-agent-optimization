"""Replay exact prices with uncertain shipping and local one-unit receipt checks."""

import argparse
import hashlib
import json
from collections import defaultdict
from functools import lru_cache
from statistics import median

from tools.sale_times import require, unique

from . import frontier_history as prior

OUT = prior.OUT.with_name("bounds-history.json")
PLAN = OUT.parents[1] / "research/bounds-history-plan.ko.md"
PLAN_PIN = "c33870e1f84adbe776d5c02756ab461e038790ec1037697f449d1c61043c460d"
PIN = "06535a4219536777b9f7318572883256348faf975b68275c08296ab11bb791af"
METHODS = (
    "all",
    "alwaysFee",
    "record",
    "recordFee",
    "wide",
    "edges",
    "exact",
    "wide2",
    "edges2",
    "exact2",
    # Follow-up controls, added after the first eight-month result.
    "edgesAll",
    "floorOnly",
    "lowFloor",
    "highFloor",
)
RUNS = ("now", "lost")
METRICS = ("first", "available", "ever", "checks", "rejected")


def select(observations):
    """Input: below-enrollment (day bit, exact price, lower total, upper total)."""
    first = second = 0
    past = []
    for bit, price, lower, upper in observations:
        require(price <= lower <= upper)
        count = 0
        for old_price, old_upper in past:
            if old_price <= price and old_upper <= lower:
                count += 1
                if count == 2:
                    break
        if count == 0:
            first |= bit
        if count < 2:
            second |= bit
        past.append((price, upper))
    return first, second


@lru_cache(maxsize=65536)
def trace(m, reduced, values):
    """Candidate flags are public. Cart masks are private upper-bound tests."""
    initial = minimum = values[0]
    fee, low = prior.rate(m, 18, True)
    _, high = prior.rate(m, 18, False)
    sale = record = ambiguous = personal = charged = bounded = actual = 0
    wide, edges, exact = [], [], []
    lower_floor, higher_floor = (m + 1) // 2, (9 * m + 9) // 10
    floor_only, low_est, high_est = [], [], []
    conservative = optimistic = 0
    for i, price in enumerate(values[1:]):
        if price is None or price >= initial:
            continue
        bit = 1 << i
        sale |= bit
        if price < minimum:
            minimum = price
            record |= bit
        if low <= price < high:
            ambiguous |= bit
        _, threshold = prior.rate(m, i + 16, reduced)
        total = price + (fee if price < threshold else 0)
        lower = price + (fee if price < low else 0)
        upper = price + (fee if price < high else 0)
        require(lower <= total <= upper)
        wide.append((bit, price, price, price + fee))
        edges.append((bit, price, lower, upper))
        exact.append((bit, price, total, total))
        # In the final stress test the monotone fee threshold is wrongly
        # assumed to stay at or above 0.9M when it can actually reach 0.75M.
        conservative_lo = price + (fee if price < lower_floor else 0)
        optimistic_lo = price + (fee if price < higher_floor else 0)
        floor_only.append((bit, price, lower, price + fee))
        low_est.append((bit, price, conservative_lo, upper))
        high_est.append((bit, price, optimistic_lo, upper))
        if price * 10 <= initial * 9:
            if conservative_lo <= initial:
                conservative |= bit
            if optimistic_lo <= initial:
                optimistic |= bit
            personal |= bit
            if price + fee <= initial:
                charged |= bit
            if lower <= initial:
                bounded |= bit
            if total <= initial:
                actual |= bit
    a, a2 = select(wide)
    b, b2 = select(edges)
    c, c2 = select(exact)
    rows = (
        sale,
        sale,
        record,
        record,
        a,
        b,
        c,
        a2,
        b2,
        c2,
        sale,
        select(floor_only)[0],
        select(low_est)[0],
        select(high_est)[0],
    )
    checks = (
        personal,
        charged,
        personal,
        charged,
        personal,
        bounded,
        actual,
        personal,
        bounded,
        actual,
        bounded,
        bounded,
        conservative,
        optimistic,
    )
    return (
        actual,
        ambiguous,
        tuple(
            (sent, sent & attempted)
            for sent, attempted in zip(rows, checks, strict=True)
        ),
    )


def outcome(target, attempts, lost):
    """A watch closes on its first confirmed hit, not the first failed cart."""
    active = attempts & ~lost
    remaining = target & ~lost
    success = active & target
    if not success:
        checks = active.bit_count()
        return 0, 0, 0, checks, checks
    earliest = success & -success
    checks = (active & (earliest - 1)).bit_count() + 1
    return (
        int(earliest == target & -target),
        int(earliest == remaining & -remaining),
        1,
        checks,
        checks - 1,
    )


def blank():
    return {
        "groups": 0,
        "registered": 0,
        "eligible": 0,
        "reachable": 0,
        "uncertainRows": 0,
        "probeDays": 0,
        "arms": {
            key: {"rows": 0, "messages": 0, "now": [0] * 5, "lost": [0] * 5}
            for key in METHODS
        },
    }


def group(stats, m, reduced, series):
    observations = [trace(m, reduced, values) for values in series]
    stats["groups"] += 1
    stats["registered"] += len(series)
    loss = prior.union(v[2][0][0] for v in observations)
    loss &= -loss
    probes = 0
    signals = [0] * len(METHODS)
    for eligible, ambiguous, variants in observations:
        stats["eligible"] += bool(eligible)
        stats["reachable"] += bool(eligible & ~loss)
        stats["uncertainRows"] += ambiguous.bit_count()
        probes |= ambiguous
        for i, (sent, attempts) in enumerate(variants):
            if not sent:
                continue
            signals[i] |= sent
            arm = stats["arms"][METHODS[i]]
            arm["rows"] += sent.bit_count()
            if not attempts:
                continue
            for run, lost in (("now", 0), ("lost", loss)):
                scores = arm[run]
                for j, n in enumerate(outcome(eligible, attempts, lost)):
                    scores[j] += n
    for name, sent in zip(METHODS, signals, strict=True):
        stats["arms"][name]["messages"] += sent.bit_count()
    return probes


def measure(month, catalog, days):
    require(len(days) == 15)
    stores = defaultdict(list)
    for k, price in days[0].items():
        stores[catalog[k][0]].append(price)
    middle = {k: int(median(values)) for k, values in stores.items()}
    stats = {term: blank() for term in prior.TERMS}
    probes = defaultdict(int)
    for batch in prior.wake.carry.groups.assign(month, catalog, days[0]):
        store = catalog[batch[0][0]][0]
        require(all(catalog[i][0] == store for i, _ in batch))
        values = [tuple(day.get(i) for day in days) for i, _ in batch]
        for term in prior.TERMS:
            probes[store] |= group(
                stats[term], middle[store], term == "reduced", values
            )
    for term in prior.TERMS:
        stats[term]["probeDays"] = sum(v.bit_count() for v in probes.values())
    trace.cache_clear()
    return stats


def build():
    months = {}
    for month in sorted(prior.wake.SOURCES):
        months[month] = measure(month, *prior.wake.load(month))
        print(month, months[month]["reduced"]["eligible"], flush=True)
    return {
        "sources": prior.wake.SOURCES,
        "prior": prior.PIN,
        "plan": PLAN_PIN,
        "metrics": list(METRICS),
        "months": months,
        "all": prior.combine(list(months.values())),
    }


def validate(stats, ref):
    arms = stats["arms"]
    require(set(arms) == set(METHODS))
    require(
        stats["groups"] == ref["groups"] and stats["registered"] == ref["registered"]
    )
    require(0 <= stats["probeDays"] <= stats["uncertainRows"] <= arms["all"]["rows"])
    require(stats["eligible"] == ref["now"]["below"]["merchandise90"][0])
    require(stats["reachable"] == ref["lost"]["below"]["merchandise90"][2])
    for name, a in arms.items():
        require(set(a) == {"rows", "messages", *RUNS})
        require(0 <= a["messages"] <= stats["groups"] * 14)
        require(a["messages"] <= a["rows"] <= 5 * a["messages"])
        for run in RUNS:
            first, available, ever, checks, rejected = a[run]
            possible = stats["eligible" if run == "now" else "reachable"]
            require(0 <= first <= available <= ever <= possible)
            require(ever + rejected == checks <= a["rows"] and rejected >= 0)
            if run == "now":
                require(first == available)
            if name in ("all", "wide2", "edges2", "exact2") or (
                run == "now"
                and name
                in ("wide", "edges", "exact", "edgesAll", "floorOnly", "lowFloor")
            ):
                require(available == ever == possible)
            if name in ("alwaysFee", "recordFee", "exact", "exact2"):
                require(not rejected)
            if name in ("all", "exact", "exact2", "record"):
                old = {
                    "all": "below",
                    "record": "price",
                    "exact": "pair",
                    "exact2": "pair2",
                }[name]
                check = ref[run][old]
                require(
                    first == check["merchandise90"][0]
                    and ever == check["merchandise90"][2]
                )
                require(
                    a["rows"] == check["rows"] and a["messages"] == check["messages"]
                )
    require(arms["edgesAll"]["now"] == arms["edges"]["now"] == arms["floorOnly"]["now"])
    require(
        arms["edges"]["now"][3] <= arms["lowFloor"]["now"][3] <= arms["wide"]["now"][3]
    )
    for metric in ("rows", "messages"):
        require(arms["edgesAll"][metric] == arms["all"][metric])
        for name in ("floorOnly", "lowFloor"):
            require(arms["edges"][metric] <= arms[name][metric] <= arms["wide"][metric])
        require(arms["all"][metric] == arms["alwaysFee"][metric])
        require(arms["record"][metric] == arms["recordFee"][metric])
        for suffix in ("", "2"):
            require(
                arms["record"][metric]
                <= arms["exact" + suffix][metric]
                <= arms["edges" + suffix][metric]
                <= arms["wide" + suffix][metric]
                <= arms["all"][metric]
            )
        for k in ("wide", "edges", "exact"):
            require(arms[k][metric] <= arms[k + "2"][metric])
    require(
        arms["exact"]["now"][3]
        <= arms["edges"]["now"][3]
        <= arms["wide"]["now"][3]
        <= arms["all"]["now"][3]
    )


def verify(data):
    raw = prior.OUT.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == data["prior"] == prior.PIN)
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == data["plan"] == PLAN_PIN)
    require(data["sources"] == prior.wake.SOURCES and data["metrics"] == list(METRICS))
    months = data["months"]
    require(set(months) == set(prior.wake.SOURCES))
    require(data["all"] == prior.combine(list(months.values())))
    ref = json.loads(raw, object_pairs_hook=unique)
    for month, stats in (*months.items(), ("all", data["all"])):
        prev = ref["all"] if month == "all" else ref["months"][month]
        require(set(stats) == set(prior.TERMS))
        for term in prior.TERMS:
            validate(stats[term], prev[term])
        for name in set(METHODS) - {"exact", "exact2"}:
            for key in ("rows", "messages"):
                require(
                    stats["reduced"]["arms"][name][key]
                    == stats["fixed"]["arms"][name][key]
                )
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    flags = parser.add_mutually_exclusive_group()
    flags.add_argument("--record", action="store_true")
    flags.add_argument("--replay", action="store_true")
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
    print("Bounds", digest, data["all"]["reduced"]["eligible"])


if __name__ == "__main__":
    main()
