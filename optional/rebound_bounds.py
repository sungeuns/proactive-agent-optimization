"""Minimal shared broadcasts for the first reachable price under bounded outages."""

import hashlib
import json
from bisect import bisect_left
from functools import cache
from itertools import product
from pathlib import Path

from tools.sale_times import require, unique

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / "research" / "rebound-bounds-plan.ko.md"
OUT = ROOT / "results" / "rebound-bounds.json"
PLAN_PIN = "f32fdf324837771204e7391522429a7c9f115e66b14a029156764e90706ec0dc"
LIMITS = {"all": (1, 2, 3), "gap": (1, 3), "single": (2,)}
# At most m outages, each covering at most w consecutive observation ticks.
CASES = ((0, 1), (1, 1), (2, 1), (4, 1), (1, 2), (1, 4), (2, 2))


def schedule(path, caps, m, w):
    """Emit iff prior eligible ticks fit in m windows of width w.

    An integer bitmask identifies emitted ticks. One greedy cover per allowed
    limit suffices. A later point never changes the start of an earlier window.
    """
    require(type(m) is int and m >= 0 and type(w) is int and w >= 1)
    require(caps and all(type(x) is int and x >= 0 for x in caps))
    require(list(caps) == sorted(set(caps)))
    ends = [0] * len(caps)
    windows = [0] * len(caps)
    sent = 0
    for t, price in enumerate(path):
        if price is None:
            continue
        require(type(price) is int and price >= 0)
        i = bisect_left(caps, price)
        if i == len(caps):
            continue
        if windows[i] <= m:
            sent |= 1 << t
        for j in range(i, len(caps)):
            if t >= ends[j]:
                windows[j] += 1
                ends[j] = t + w
    return sent


def losses(n, m, w):
    """Brute-force all unions of intervals, including empty and overlapping ones."""
    single = {0} | {
        ((1 << length) - 1) << start
        for length in range(1, min(w, n) + 1)
        for start in range(n - length + 1)
    }
    patterns = {0}
    for _ in range(m):
        patterns = {x | y for x in single for y in patterns}
    return patterns


@cache
def exhaustive(n, m, w):
    """For each eligible mask, encode passing publication subsets in a bitset.

    Bit s corresponds to a publisher sending in precisely the slots of s.
    Derive outcomes from actual reachable sets, independently of schedule().
    """
    outages = losses(n, m, w)
    tables = []
    for eligible in range(1 << n):
        survivor_masks = {eligible & ~lost for lost in outages}
        first_pass = any_pass = 0
        for sent in range(1 << n):
            first = eventual = True
            for full in survivor_masks:
                partial = full & sent
                if (partial & -partial) != (full & -full):
                    first = False
                if full and not partial:
                    eventual = False
                    break
            if first:
                first_pass |= 1 << sent
            if eventual:
                any_pass |= 1 << sent
        tables.append((first_pass, any_pass))
    return tables, len(outages)


@cache
def subsets(available):
    mask = 0
    for sent in range(available + 1):
        if not (sent & ~available):
            mask |= 1 << sent
    return mask


@cache
def minimum(passing):
    count, unique_mask = 100, None
    while passing:
        bit = passing & -passing
        sent = bit.bit_length() - 1
        if sent.bit_count() < count:
            count, unique_mask = sent.bit_count(), sent
        elif sent.bit_count() == count:
            unique_mask = None
        passing ^= bit
    return count, unique_mask


def validate(path, caps, groups):
    n = len(path)
    eligible = [
        sum(1 << t for t, p in enumerate(path) if p is not None and p <= cap)
        for cap in caps
    ]
    times = [[t for t in range(n) if row & (1 << t)] for row in eligible]
    # Joining immediately before any tick makes that tick necessary whenever
    # some allowed budget can admit the observed price.
    fresh = 0
    for start in range(n):
        for row in eligible:
            suffix = row >> start
            fresh |= (suffix & -suffix) << start
    require(fresh == eligible[-1])
    options = subsets(eligible[-1])
    groups["paths"] += 1
    groups["eligible_ticks"] += eligible[-1].bit_count()
    groups["join_every_tick"] += fresh.bit_count()
    for m, w in CASES:
        target = groups["variants"][f"{m}x{w}"]
        checks, patterns = exhaustive(n, m, w)
        first = eventual = options
        for row in eligible:
            first &= checks[row][0]
            eventual &= checks[row][1]
        proposed = schedule(path, caps, m, w)
        count, optimum = minimum(first)
        require(optimum == proposed)
        # Every passing schedule must include this exact minimal schedule.
        require(first.bit_count() == (1 << (eligible[-1].bit_count() - count)))
        target["send"] += count
        target["patterns_by_cap"] += patterns * len(caps)
        target["subsets"] += options.bit_count()
        target["passing"] += first.bit_count()
        if w == 1:
            first_k = set()
            for sequence in times:
                first_k.update(sequence[: m + 1])
            require(proposed == sum(1 << t for t in first_k))
            cheapest = sorted(times[-1], key=path.__getitem__)[: m + 1]
            offline = sum(1 << t for t in cheapest)
            require(eventual & (1 << offline))
            require(minimum(eventual)[0] == len(cheapest))
            target["offline_any"] += len(cheapest)
        else:
            arbitrary = schedule(path, caps, m * w, 1)
            require(not proposed & ~arbitrary)
            target["saved_vs_arbitrary"] += arbitrary.bit_count() - count
            target["strictly_smaller"] += int(proposed != arbitrary)


def report():
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_PIN)
    out = {}
    for name, caps in LIMITS.items():
        stats = {"paths": 0, "eligible_ticks": 0, "join_every_tick": 0, "variants": {}}
        for m, w in CASES:
            stats["variants"][f"{m}x{w}"] = {
                "send": 0,
                "patterns_by_cap": 0,
                "subsets": 0,
                "passing": 0,
                **(
                    {"offline_any": 0}
                    if w == 1
                    else {"saved_vs_arbitrary": 0, "strictly_smaller": 0}
                ),
            }
        for n in range(6):
            for path in product((None, 1, 2, 3), repeat=n):
                validate(path, caps, stats)
        out[name] = stats
    return {"plan": PLAN_PIN, "domains": out}


def main():
    data = report()
    require(json.loads(OUT.read_bytes(), object_pairs_hook=unique) == data)
    print("First reachable offers and minimum broadcast schedules verified.")


if __name__ == "__main__":
    main()
