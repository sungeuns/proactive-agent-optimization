"""Small portfolios and the complete cost of each price-drop response body."""

import argparse
import csv
import json
import random
from collections import Counter, defaultdict
from typing import NamedTuple

from . import directory_history as lab
from . import directory_transfer as transfer

REPORT = lab.ROOT / "results/directory-small.json"
LOOKUP = "af6c2ff195c6a70a0991523e21d9f2647233caa08511c8eabeafcc84ad4f5fda"
FIRST = "26cd50d75ca194f62c5dea1e8dd8ff9308f8c217660edd877b9366bc7b5bf9e2"
GROUPS = 15
SEEDS = (724, 725)
SIZES = (5, 20, 100, 500)
CAPS = (1, 2, 4, 8, 16, 32, 64)
ARMS = ("direct", "rotation", "prices", "only", "late", "resume")
POOLS = ("group", "scattered")
DAYS = 31 - transfer.SPLIT
EMPTY = transfer.compressed([])


class Costs(NamedTuple):
    shops: dict
    group: list
    all: int
    lower: dict
    recovered: dict
    extra_group: list
    extra_all: int


def states(enrolled):
    path = lab.SOURCES / "lookup_premise.csv"
    if lab.digest(path.read_bytes()) != LOOKUP:
        raise ValueError("Unexpected PriceCatcher premises lookup")
    labels = {}
    with path.open(encoding="utf-8-sig") as stream:
        for row in csv.DictReader(stream):
            seller = int(row["premise_code"])
            if seller in labels:
                raise ValueError("Repeated premise code")
            labels[seller] = row["state"].strip()
    sizes = Counter()
    for seller, items in enrolled.items():
        sizes[labels.get(seller)] += len(items)
    chosen = sorted(s for s, n in sizes.items() if s and n >= max(SIZES))
    if len(chosen) != GROUPS:
        raise ValueError("Study population changed")
    groups = {s: chosen.index(v) for s, v in labels.items() if v in chosen}
    return groups, {s for s, v in labels.items() if v}


def costs(before, after, groups, last):
    """Identical tuple encoding, complete group list, no buyer interest."""
    drops = transfer.public(before, after)["prices"]
    by_group = [[] for _ in range(GROUPS)]
    lower = defaultdict(dict)
    for seller, item, price in drops:
        lower[seller][item] = price
        if seller in groups:
            by_group[groups[seller]].append((seller, item, price))
    reappeared = []
    extra = [[] for _ in range(GROUPS)]
    recovered = defaultdict(dict)
    for s in sorted(after):
        old = before.get(s, {})
        for i, p in sorted(after[s].items()):
            if i not in old and p < last.get(s, {}).get(i, 0):
                recovered[s][i] = p
                reappeared.append((s, i, p))
                if s in groups:
                    extra[groups[s]].append((s, i, p))
    return Costs(
        {
            s: transfer.compressed([(s, i, p) for i, p in sorted(items.items())])
            for s, items in after.items()
        },
        [transfer.compressed(rows) for rows in by_group],
        transfer.compressed(drops),
        dict(lower),
        dict(recovered),
        [transfer.compressed([a, b]) for a, b in zip(by_group, extra, strict=True)],
        transfer.compressed([drops, reappeared]),
    )


class Snapshot(NamedTuple):
    eligible: dict
    marked: dict
    recovered: dict
    hits: Counter
    gaps: Counter


def matches(enrolled, public):
    return {
        s: {
            i
            for i in public[s].keys() & enrolled[s].keys()
            if 10 * public[s][i] <= 9 * enrolled[s][i]
        }
        for s in enrolled.keys() & public.keys()
    }


def labels(enrolled, source, fees):
    """Oracle labels stay out of the policy, including after missed first arrivals."""
    left = {s: set(items) for s, items in enrolled.items()}
    snapshots = []
    for t in range(transfer.SPLIT - 1, len(source)):
        before, now = source[t - 1], source[t]
        eligible = {}
        fees_today = fees[t - transfer.SPLIT + 1]
        marked = matches(enrolled, fees_today.lower)
        recovered = matches(enrolled, fees_today.recovered)
        hits, gaps = Counter(), Counter()
        for s in enrolled.keys() & now.keys():
            eligible_now = {
                i
                for i in enrolled[s].keys() & now[s].keys()
                if 10 * now[s][i] <= 9 * enrolled[s][i]
            }
            if not eligible_now:
                continue
            eligible[s] = eligible_now
            old = before.get(s, {})
            first = left[s] & eligible_now
            left[s].difference_update(first)
            hits[s] = len(first & old.keys())
            gaps[s] = len(first) - hits[s]
        snapshots.append(Snapshot(eligible, marked, recovered, hits, gaps))
    return snapshots


def choose(reader, cycle, limit, mode, marked, recovered):
    active = [s for s in cycle if reader.pending[s]]
    if mode == "rotation":
        return set(active[:limit]), 0
    if mode == "direct":
        ranked = sorted(active, key=lambda s: -len(reader.pending[s]) * reader.rate[s])
        return set(ranked[:limit]), 0
    if not active:
        return set(), 0
    counts = {
        s: len(marked[s] & reader.pending[s]) for s in marked if s in reader.pending
    }
    extra = (
        {s: len(recovered[s] & reader.pending[s]) for s in recovered}
        if mode == "resume"
        else {}
    )
    if mode in ("only", "resume"):
        active = [s for s in active if counts.get(s) or extra.get(s)]
    ranked = sorted(
        active,
        key=lambda s: (
            -counts.get(s, 0),
            -extra.get(s, 0),
            -len(reader.pending[s]) * reader.rate[s],
        ),
    )
    return set(ranked[: limit - 1]), 1


def run(local, prior, source, fees, group, seed):
    """One nested portfolio, independent state for every read limit and arm."""
    cycle = sorted(local)
    random.Random(seed).shuffle(cycle)
    snapshots = labels(local, source, fees)
    meta = Counter(
        shops=len(local),
        setup=sum(fees[0].shops[s] for s in local),
        hits=sum(t.hits.total() for t in snapshots[1:]),
        gaps=sum(t.gaps.total() for t in snapshots[1:]),
        all_reads=len(local) * DAYS,
        all_bytes=sum(f.shops.get(s, EMPTY) for s in local for f in fees[1:]),
    )
    arms = {}
    for cap in CAPS:
        readers = {mode: lab.ActiveReader(local, prior) for mode in ARMS}
        totals = {mode: Counter() for mode in ARMS}
        for t, row in enumerate(snapshots[1:]):
            at = (t * cap) % len(cycle)
            turn = cycle[at:] + cycle[:at]
            for mode, reader in readers.items():
                bulletin = t if mode == "late" else t + 1
                picks, paid = choose(
                    reader,
                    turn,
                    cap,
                    mode,
                    snapshots[bulletin].marked,
                    snapshots[bulletin].recovered,
                )
                if mode == "direct":
                    direct = picks
                reader.observe(picks, row.eligible)
                posted = fees[bulletin]
                country, regions = (
                    (posted.extra_all, posted.extra_group)
                    if mode == "resume"
                    else (posted.all, posted.group)
                )
                board = country if group is None else regions[group]
                totals[mode].update(
                    hits=sum(row.hits[s] for s in picks),
                    gaps=sum(row.gaps[s] for s in picks),
                    gained=sum(row.hits[s] for s in picks - direct),
                    lost=sum(row.hits[s] for s in direct - picks),
                    reads=len(picks) + paid,
                    directory_gets=paid,
                    shop_bytes=sum(fees[t + 1].shops.get(s, EMPTY) for s in picks),
                    board_bytes=board * paid,
                    country_bytes=country * paid,
                )
        arms[str(cap)] = totals
    return meta, arms


def portfolio(population, size, seed):
    pairs = sorted((s, i) for s, items in population.items() for i in items)
    # Sampling a common full prefix keeps smaller portfolios nested.
    sample = random.Random(seed).sample(pairs, max(SIZES))
    local = defaultdict(dict)
    for s, i in sample[:size]:
        local[s][i] = population[s][i]
    return dict(local)


def replay(month):
    source = list(lab.daily(month, transfer.PIN[month]))
    shops, _, scores, _, _, _ = lab.training(iter(source), transfer.SPLIT)
    groups, known = states(shops)
    last = defaultdict(dict)
    fees = []
    for t, now in enumerate(source):
        if t >= transfer.SPLIT - 1:
            fees.append(costs(source[t - 1], now, groups, last))
        for s, items in now.items():
            last[s].update(items)
    rates = {s: scores[s] / len(items) for s, items in shops.items()}
    report = {
        "sha256": transfer.PIN[month],
        "lookup": LOOKUP,
        "unmatched_shops": len(set().union(*source) - known),
        "unmatched_enrolled": len(shops.keys() - known),
        "excluded_watches": sum(len(shops[s]) for s in shops.keys() - groups.keys()),
        "country_bytes": sum(f.all for f in fees[1:]),
        "group_bytes": [sum(f.group[k] for f in fees[1:]) for k in range(GROUPS)],
    }
    for pool in POOLS:
        cohorts = {}
        for size in SIZES:
            population = Counter()
            arms = {str(c): {a: Counter() for a in ARMS} for c in CAPS}
            for g in range(GROUPS):
                group = g if pool == "group" else None
                subset = {
                    s: I
                    for s, I in shops.items()
                    if group is None or groups.get(s) == group
                }
                for j in SEEDS:
                    seed = g * 1000 + j
                    local = portfolio(subset, size, seed)
                    prior = {s: rates[s] * len(items) for s, items in local.items()}
                    meta, results = run(local, prior, source, fees, group, seed)
                    population.update(meta)
                    for cap, rows in results.items():
                        base = rows["direct"]
                        for mode, row in rows.items():
                            row["more"] = int(row["hits"] > base["hits"])
                            row["fewer"] = int(row["hits"] < base["hits"])
                            row["smaller"] = int(
                                row["shop_bytes"] + row["board_bytes"]
                                < base["shop_bytes"]
                            )
                            arms[cap][mode].update(row)
            cohorts[str(size)] = {"population": dict(population), "arms": arms}
        report[pool] = cohorts
    return report


def encode(data):
    return (json.dumps(data, sort_keys=True, separators=(",", ":")) + "\n").encode()


def verify(data):
    if data.keys() != transfer.PIN.keys():
        raise ValueError("Missing replay")
    initial = json.loads(encode(data))
    for panel in initial.values():
        for pool in POOLS:
            for cohort in panel[pool].values():
                for rows in cohort["arms"].values():
                    rows.pop("resume", None)
    if lab.digest(encode(initial)) != FIRST:
        raise ValueError("Initial comparison changed")
    count = len(SEEDS) * GROUPS
    for month, panel in data.items():
        if (
            panel["sha256"] != transfer.PIN[month]
            or panel["lookup"] != LOOKUP
            or panel["unmatched_enrolled"] > panel["unmatched_shops"]
            or len(panel["group_bytes"]) != GROUPS
            or not all(0 < x < panel["country_bytes"] for x in panel["group_bytes"])
        ):
            raise ValueError("Unrecognized input or missing bulletin")
        for pool in POOLS:
            last = Counter()
            for size in SIZES:
                p = panel[pool][str(size)]
                pop = p["population"]
                if not (
                    count <= pop["shops"] <= size * count
                    and pop["hits"] + pop["gaps"] <= size * count
                    and pop["all_reads"] == pop["shops"] * DAYS
                    and all(pop[k] >= last[k] for k in pop)
                ):
                    raise ValueError("Invalid cohort or nested sample")
                last = pop
                for cap in CAPS:
                    arms = p["arms"][str(cap)]
                    if set(arms) != set(ARMS):
                        raise ValueError("Missing arm")
                    for mode, r in arms.items():
                        base = arms["direct"]["hits"]
                        if not (
                            all(type(v) is int and v >= 0 for v in r.values())
                            and r["hits"] == base + r["gained"] - r["lost"]
                            and r["lost"] <= base
                            and r["hits"] + r["lost"] <= pop["hits"]
                            and r["gaps"] <= pop["gaps"]
                            and r["reads"] <= count * cap * DAYS
                            and r["reads"] - r["directory_gets"] <= pop["all_reads"]
                            and r["shop_bytes"] <= pop["all_bytes"]
                            and r["more"] + r["fewer"] <= count
                            and r["smaller"] <= count
                        ):
                            raise ValueError("Mismatched paired evidence or costs")
                        if mode in ("rotation", "direct"):
                            if (
                                r["directory_gets"]
                                or r["country_bytes"]
                                or r["board_bytes"]
                            ):
                                raise ValueError("Unexpected bulletin")
                        elif not (
                            0 < r["directory_gets"] <= count * DAYS
                            and 0 < r["board_bytes"] <= r["country_bytes"]
                            and (
                                pool == "group"
                                or r["board_bytes"] == r["country_bytes"]
                            )
                            and (
                                cap > 1
                                or r["reads"] == r["directory_gets"] == count * DAYS
                                and r["shop_bytes"] == r["hits"] == r["gaps"] == 0
                            )
                        ):
                            raise ValueError("Invalid paid document cost")
                        if mode != "late" and cap > size and r["hits"] != pop["hits"]:
                            raise ValueError("Missed visible event with ample budget")
                        if mode == "resume" and cap > size and r["gaps"] != pop["gaps"]:
                            raise ValueError("Missed first post-gap observation")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    act = parser.add_mutually_exclusive_group(required=True)
    act.add_argument("--save", action="store_true")
    act.add_argument("--check", action="store_true")
    args = parser.parse_args()
    data = (
        {m: replay(m) for m in transfer.PIN}
        if args.replay or args.save
        else json.loads(REPORT.read_bytes())
    )
    verify(data)
    raw = encode(data)
    if args.save:
        REPORT.write_bytes(raw)
    elif raw != REPORT.read_bytes():
        raise ValueError("Small portfolios changed")
    print({k: v["country_bytes"] for k, v in data.items()})


if __name__ == "__main__":
    main()
