"""Paired causal quote scheduling under a common rate and optional per-owner cap."""

import argparse
import csv
import gzip
import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from tools.sale_times import require, unique

from . import doorway_demand as prior
from .fold import digest

OUT = prior.OUT.with_name("doorway-burst.json")
PIN = "864f7702c476a17088dd3455351a21619947ffd6d218cc3598a7a4930e6bae84"
BANDS = prior.BANDS
CAUSES = ("read_miss", "failed", "delayed", "competing")


@dataclass(frozen=True)
class Rule:
    capacity: int = 1
    refill: int = 1
    cap: int = 68
    fresh: bool = False
    guard: bool = False
    width: int = 16
    daily_above: int | None = None


LIMITS = (1, 4, 8)
MODES = {
    "single": Rule(width=1),
    "one": Rule(),
    "burst4": Rule(4),
    "burst8": Rule(8),
    **{f"fresh{k}": Rule(k, fresh=True) for k in LIMITS},
    **{f"daily{k}": Rule(k, fresh=True, daily_above=0) for k in LIMITS},
    **{f"busy{k}": Rule(k, fresh=True, daily_above=16) for k in LIMITS},
    **{f"flat{k}": Rule(k, refill=k, cap=prior.N * k) for k in (2, 3, 4, 8, 16)},
    **{f"cap{cap}_{k}": Rule(k, cap=cap) for cap in (10, 16, 20) for k in LIMITS},
    **{f"guard{k}": Rule(k, fresh=True, guard=True) for k in LIMITS},
    **{f"guard10_{k}": Rule(k, cap=10, fresh=True, guard=True) for k in LIMITS},
}


@dataclass
class Trace:
    found: list
    reads: int
    carts: int
    peak: int


def replay(paths, caps, rule, audit=None):
    """No oracle or future observation is used to choose a quote."""
    n = len(caps)
    require(
        all(
            type(v) is int and v > 0
            for v in (rule.capacity, rule.refill, rule.cap, rule.width)
        )
    )
    require(
        rule.daily_above is None
        or (type(rule.daily_above) is int and rule.daily_above >= 0 and rule.fresh)
    )
    require(n == len(paths) > 0 and 0 < rule.refill <= rule.capacity and rule.cap > 0)
    pending = set(range(n))
    found = [None] * n
    start = next_quote = reads = carts = tokens = peak = 0
    fees = {}
    previous = {}
    last_uncertain_day = -1
    restricted = rule.daily_above is not None and n > rule.daily_above
    for tick in range(len(paths[0])):
        if not pending or carts == rule.cap:
            break
        tokens = min(rule.capacity, tokens + rule.refill, rule.cap - carts)
        selected = sorted(pending, key=lambda i, start=start: (i - start) % n)[
            : rule.width
        ]
        start = (selected[-1] + 1) % n
        reads += 1
        candidates = []
        for i in selected:
            row = paths[i][tick]
            if row is None:
                continue
            unit, low, revision = row[:3]
            key = i, revision
            floor = unit + fees[key] if key in fees else low
            new = key not in previous or floor < previous[key]
            previous[key] = floor
            if floor > caps[i]:
                continue
            uncertain = (
                key not in fees and revision == (1, True) and unit + 250 > caps[i]
            )
            if uncertain and rule.guard:
                continue
            rank = (
                (restricted and uncertain, not new, floor - caps[i])
                if rule.fresh
                else (False,)
            )
            candidates.append((rank, (i - next_quote) % n, i))
        chosen = []
        for choice in sorted(candidates):
            if len(chosen) >= tokens:
                break
            if choice[0][0]:
                if last_uncertain_day == tick // 4:
                    continue
                last_uncertain_day = tick // 4
            chosen.append(choice)
        charged = []
        for _, _, i in chosen:
            carts += 1
            tokens -= 1
            next_quote = (i + 1) % n
            unit, low, revision, total = paths[i][tick]
            require(total >= low)
            if total <= caps[i]:
                found[i] = tick
                pending.remove(i)
            else:
                fees[i, revision] = total - unit
            charged.append(i)
        require(carts <= min(rule.cap, (tick + 1) * rule.refill))
        peak = max(peak, len(charged))
        if audit is not None:
            audit.append((selected, charged))
    return Trace(found, reads, carts, peak)


def diagnose(audit, trace, truth):
    """Post hoc decomposition. Only valid for the reference with one check per tick."""
    causes = Counter(dict.fromkeys(CAUSES, 0))
    hits = Counter(t for t in truth if t is not None)
    for i, goal in enumerate(truth):
        if goal is None or trace.found[i] == goal:
            continue
        selected, charged = audit[goal]
        if i not in selected:
            causes["read_miss"] += 1
            continue
        require(len(charged) == 1 and charged[0] != i)
        j = charged[0]
        if trace.found[j] != goal:
            causes["failed"] += 1
        elif truth[j] == goal:
            causes["competing"] += 1
        else:
            causes["delayed"] += 1
    causes.update(ceiling=len(hits), max_collision=max(hits.values(), default=0))
    return causes


def metrics(trace, truth, ref, single):
    gains, losses = prior.paired(trace.found, ref.found, truth)
    single_gain, single_loss = prior.paired(trace.found, single.found, truth)
    delays = [
        t - goal for t, goal in zip(trace.found, truth, strict=True) if t is not None
    ]
    require(all(d >= 0 for d in delays))
    difference = trace.carts - ref.carts
    return Counter(
        exact=delays.count(0),
        eventual=len(delays),
        lag=sum(delays),
        reads=trace.reads,
        carts=trace.carts,
        total=trace.reads + trace.carts,
        gain=gains,
        loss=losses,
        single_gain=single_gain,
        single_loss=single_loss,
        more=int(difference > 0),
        less=int(difference < 0),
        extra=max(0, difference),
        saved=max(0, -difference),
        peak=trace.peak,
    )


def merge(dest, values, maximum):
    for key, v in values.items():
        if key == maximum:
            dest[key] = max(dest[key], v)
        else:
            dest[key] += v


def empty():
    return {"base": Counter(), "modes": {k: Counter() for k in MODES}}


def tally(groups, slots, free):
    inventory = prior.catalog(slots, {i for g, _, _ in groups for i, _ in g}, free)
    result = {}
    for group, _, _ in groups:
        n = len(group)
        band = BANDS[int(n > 1) + int(n > 4) + int(n > 16)]
        if band not in result:
            result[band] = empty()
        table = result[band]
        paths = [inventory[i] for i, _ in group]
        caps = [c for _, c in group]
        truth = [
            next((t for t, r in enumerate(path) if r and r[3] <= c), None)
            for path, c in zip(paths, caps, strict=True)
        ]
        audit = []
        ref = replay(paths, caps, MODES["one"], audit)
        single = ref if n == 1 else replay(paths, caps, MODES["single"])
        base = diagnose(audit, ref, truth)
        base.update(
            buyers=1,
            pairs=n,
            first=sum(t is not None for t in truth),
            opening=truth.count(0),
        )
        merge(table["base"], base, "max_collision")
        cache = {MODES["one"]: ref, MODES["single"]: single}
        for name, rule in MODES.items():
            # One watched SKU needs at most one quote per tick. Identical reached states
            # can share a simulated trace, never a quote across different owners.
            if n == 1 and not rule.guard and ref.carts < rule.cap:
                trace = ref
            else:
                if rule not in cache:
                    cache[rule] = replay(paths, caps, rule)
                trace = cache[rule]
            merge(table["modes"][name], metrics(trace, truth, ref, single), "peak")
    return result


def monthly(root, month):
    pool = prior.stow.source.lead.pool
    path = root / (month + ".csv.gz")
    require(digest(path) == prior.stow.source.lead.board.MONTHS[month])
    with gzip.open(path, "rt", newline="") as f:
        reader = csv.reader(f)
        require(next(reader) == pool.HEADER.split(","))
        groups, slots = prior.read(reader)
    free = {
        i
        for g, _, _ in groups
        for i, _ in g
        if pool.assignment("unsignalled-products", i)[0] < 5
    }
    table = tally(groups, slots, free)
    print(
        month,
        *(sum(v["modes"][m]["exact"] for v in table.values()) for m in MODES),
        flush=True,
    )
    return table


def sources():
    return {
        p.name: digest(p)
        for p in (prior.OUT, Path(prior.__file__), Path(prior.stow.basis.__file__))
    }


def build(root):
    return {
        "sources": sources(),
        "months": {m: monthly(root, m) for m in prior.stow.basis.MONTHS},
    }


def totals(data, band=None):
    require(band is None or band in BANDS)
    result = empty()
    for month in data["months"].values():
        for b, row in month.items():
            if band is not None and band != b:
                continue
            merge(result["base"], row["base"], "max_collision")
            for name in MODES:
                merge(result["modes"][name], row["modes"][name], "peak")
    return result


def check(data):
    require(set(data) == {"sources", "months"})
    require(
        data["sources"] == sources()
        and tuple(data["months"]) == prior.stow.basis.MONTHS
    )
    old = prior.load()["months"]
    for name, month in data["months"].items():
        require(set(month) == set(old[name]))
        for band, row in month.items():
            require(set(row) == {"base", "modes"})
            b = row["base"]
            r = row["modes"]
            require(
                set(b)
                == {
                    "buyers",
                    "pairs",
                    "first",
                    "opening",
                    "ceiling",
                    "max_collision",
                    *CAUSES,
                }
            )
            require(all(type(v) is int and v >= 0 for v in b.values()))
            require(b["ceiling"] <= b["first"] <= b["ceiling"] * b["max_collision"])
            for key in ("buyers", "pairs", "first", "opening"):
                require(b[key] == old[name][band]["base"][key])
            require(b["first"] == r["one"]["exact"] + sum(b[k] for k in CAUSES))
            for method, limit, baseline in (
                ("single", "one", "single"),
                ("one", "one", "stable"),
                ("flat16", "open", "stable"),
            ):
                for key in ("reads", "carts", "exact", "lag", "eventual"):
                    require(r[method][key] == old[name][band][limit][baseline][key])
            require(tuple(r) == tuple(MODES))
            for method, counts in r.items():
                rule = MODES[method]
                require(
                    set(counts)
                    == {
                        "reads",
                        "carts",
                        "total",
                        "peak",
                        "exact",
                        "eventual",
                        "lag",
                        "gain",
                        "loss",
                        "single_gain",
                        "single_loss",
                        "extra",
                        "saved",
                        "more",
                        "less",
                    }
                )
                require(all(type(n) is int and n >= 0 for n in counts.values()))
                require(counts["exact"] <= counts["eventual"] <= b["first"])
                require(
                    counts["exact"]
                    == r["single"]["exact"]
                    + counts["single_gain"]
                    - counts["single_loss"]
                )
                require(counts["more"] + counts["less"] <= b["buyers"])
                require(
                    counts["extra"] >= counts["more"]
                    and counts["saved"] >= counts["less"]
                )
                require(
                    counts["eventual"]
                    <= counts["carts"]
                    <= counts["reads"] * rule.refill
                )
                require(counts["reads"] <= b["buyers"] * prior.N)
                require(
                    counts["exact"]
                    == r["one"]["exact"] + counts["gain"] - counts["loss"]
                )
                require(
                    counts["carts"]
                    == r["one"]["carts"] + counts["extra"] - counts["saved"]
                )
                require(counts["total"] == counts["reads"] + counts["carts"])
                require(
                    counts["peak"] <= rule.capacity
                    and counts["carts"] <= b["buyers"] * rule.cap
                )
                if rule.capacity == 1:
                    require(counts["exact"] <= b["ceiling"])


def load():
    require(digest(OUT) == PIN)
    data = json.loads(OUT.read_text(), object_pairs_hook=unique)
    check(data)
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cosmetics", type=Path)
    args = parser.parse_args()
    data = load()
    if args.cosmetics:
        require(data == build(args.cosmetics))
    for band in (None, "larger"):
        result = totals(data, band)
        print(band, result["base"])
        for name, counts in result["modes"].items():
            print(name, dict(counts))


if __name__ == "__main__":
    main()
