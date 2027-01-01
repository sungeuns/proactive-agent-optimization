"""Offline first-choice replay with an independent, possibly absent, full local copy."""

import argparse
import hashlib
import json
from collections import Counter
from functools import cache
from typing import NamedTuple

from optional import relaytime_history as src
from optional import splitfare_history as baseline

TARGET = baseline.TARGET.with_name("clearwin-history.json")
PIN = "198638505128cbb51f1b30a3306e5db451aa9a8538d659c692f74613a74139c1"
HOURS = 48
LIST = 110000
THRESHOLD = 100000
DELAYS = (0, 3, 6, 12, 24, HOURS)
METHODS = ("horizon", "remaining", "now", "amount", "rank", "now3", "rank3")
LABELS = ("first", "late", "miss", "lateHours")
PAIR = ("rankFirstGain", "rankFirstLoss", "rankAnyGain", "rankAnyLoss")


def require(value):
    if not value:
        raise ValueError("Inconsistent delayed replay")


def charged(row):
    return LIST - row.amount < THRESHOLD


def score(row, fee):
    return LIST - row.amount + fee * charged(row), -row.end, row.key


def bitmask(hours):
    return sum(1 << h for h in hours)


def by_band(rows):
    buckets = [[], []]
    for row in rows:
        buckets[charged(row)].append(row)
    return tuple(
        tuple(sorted(items, key=lambda o: (-o.amount, -o.end, o.key)))
        for items in buckets
    )


def retain(all_hours, k):
    return frozenset(
        o.key for groups in all_hours for items in groups for o in items[:k]
    )


class Panel(NamedTuple):
    raw: tuple
    shown: dict
    omitted: dict
    costs: dict
    longest: int | None


def panel(rows):
    active = tuple(tuple(o for o in rows if o.start <= t < o.end) for t in range(HOURS))
    # Here all validity boundaries are integer hours. Every segment is examined.
    groups = [by_band(batch) for batch in active]
    kept = {k: retain(groups, k) for k in (2, 3)}
    visible = {
        k: tuple(
            tuple(tuple(o for o in batch if o.key in keys) for batch in pair)
            for pair in groups
        )
        for k, keys in kept.items()
    }
    cost = {"rawBytes": baseline.wire(offers=[o.raw() for o in rows])}
    for k, keys in kept.items():
        cost[f"rows{k}"] = len(keys)
        cost[f"bytes{k}"] = baseline.wire(
            count=len(rows), offers=[o.raw() for o in rows if o.key in keys]
        )
    leaders = Counter(
        min(batch, key=lambda x: score(x, 6000)).key for batch in active if batch
    )
    return Panel(
        active,
        visible,
        {k: len(keys) < len(rows) for k, keys in kept.items()},
        cost,
        leaders.most_common(1)[0][0] if leaders else None,
    )


@cache
def prepare(group, n):
    return panel(src.offers(group, n))


def oracle(batch, fee, blocked):
    # Direct comparison of all active rows, independent of visible bands.
    eligible = []
    for o in batch:
        if o.key in blocked:
            continue
        total = 110000 - o.amount
        if total < 100000:
            total += fee
        if total < 110000:
            eligible.append((total, -o.end, o.key))
    return min(eligible, default=None)


class Proof(NamedTuple):
    best: tuple | None
    bound: tuple | None

    def unknown(self, cap, *, amount_only=False):
        if not self.bound or self.bound[0] > cap or self.bound[0] >= LIST:
            return False
        if not self.best:
            return True
        if amount_only:
            return self.bound[0] <= self.best[0]
        return self.bound < self.best


def judge(groups, k, omitted, fee, blocked):
    best = bound = None
    for live in groups:
        candidate = next((x for x in live if x.key not in blocked), None)
        if candidate:
            rank = score(candidate, fee)
            if rank[0] < LIST and (best is None or rank < best):
                best = rank
        if omitted and len(live) >= k and all(x.key in blocked for x in live[:k]):
            rank = score(live[k - 1], fee)
            if bound is None or rank < bound:
                bound = rank
    return Proof(best, bound)


def decisions(view, fee, blocked):
    # Integer bitsets encode the hourly oracle and the certified hourly choices.
    values = {cap: [0] * 9 for cap in src.LIMITS}
    for t, raw in enumerate(view.raw):
        truth = oracle(raw, fee, blocked)
        two, three = (
            judge(view.shown[k][t], k, view.omitted[k], fee, blocked) for k in (2, 3)
        )
        for cap, bits in values.items():
            exact = truth if truth and truth[0] <= cap else None
            if exact:
                bits[0] |= 1 << t
            for i, proof in enumerate((two, three)):
                active = proof.best if proof.best and proof.best[0] <= cap else None
                any_doubt = proof.bound is not None
                cost_doubt = proof.unknown(cap, amount_only=True)
                rank_doubt = proof.unknown(cap)
                require(rank_doubt <= cost_doubt <= any_doubt)
                if not rank_doubt:
                    require(active == exact)
                if any_doubt:
                    bits[1 + i] |= 1 << t
                if cost_doubt:
                    bits[3 + i] |= 1 << t
                if rank_doubt:
                    bits[5 + i] |= 1 << t
                if active:
                    bits[7 + i] |= 1 << t
    return values


@cache
def tables(group, n, case):
    view = prepare(group, n)
    fee, rule = baseline.CASES[case]
    excluded = {
        "none": (),
        "even": range(2, n + 1, 2),
        "tenth": range(10, n + 1, 10),
        "single": (view.longest,),
    }[rule]
    return decisions(view, fee, frozenset(excluded))


def possible(bits, allowed):
    gold, any2, any3, amount, _, rank, rank3, visible, visible3 = bits
    target = gold & allowed
    unclear = allowed & any2
    first = visible & allowed
    extra = visible3 & allowed
    checks = (
        0 if unclear else first,
        first & (-1 << unclear.bit_length()),
        first & ~any2,
        first & ~amount,
        first & ~rank,
        extra & ~any3,
        extra & ~rank3,
    )
    require(all(not (m & ~target) for m in checks))
    require(
        not (
            (checks[0] & ~checks[1])
            | (checks[1] & ~checks[2])
            | (checks[2] & ~checks[3])
            | (checks[3] & ~checks[4])
            | (checks[4] & ~checks[6])
            | (checks[2] & ~checks[5])
            | (checks[5] & ~checks[6])
        )
    )
    return target, checks


def first(mask):
    return (mask & -mask).bit_length() - 1 if mask else HOURS


def summarize(paths, delays=DELAYS):
    # The file becomes available before that hour's check; no action triggers it.
    out = {}
    for lag in delays:
        counts = [[0, 0, 0, 0] for _ in METHODS]
        pair = [0, 0, 0, 0]
        for (target, checks), weight in paths.items():
            ref = first(target)
            if ref == HOURS:
                continue
            ready = target & (-1 << lag)
            times = [first(m | ready) for m in checks]
            for t, row in zip(times, counts, strict=True):
                require(t >= ref)
                row[0 if t == ref else 2 if t == HOURS else 1] += weight
                if ref < t < HOURS:
                    row[3] += (t - ref) * weight
            rank, three = times[4:6]
            for i, matched in enumerate(
                (
                    rank == ref < three,
                    three == ref < rank,
                    rank < three == HOURS,
                    three < rank == HOURS,
                )
            ):
                if matched:
                    pair[i] += weight
        out["never" if lag == HOURS else str(lag)] = {
            **dict(zip(METHODS, counts, strict=True)),
            "paired": pair,
        }
    return out


def analyze(profiles, n, case, old):
    paths = Counter()
    watched = unclear = 0
    for (group, allowed, cap), weight in profiles.items():
        bits = tables(group, n, case)[cap]
        watched += weight
        if bits[1] & allowed:
            unclear += weight
        paths[possible(bits, allowed)] += weight
    goal = sum(w for (mask, _), w in paths.items() if mask)
    require(unclear == old["fallbackWatches"] and goal == old["rawFirst"])
    outcome = summarize(paths)
    for method in METHODS:
        require(outcome["0"][method] == [goal, 0, 0, 0])
        prior = goal
        misses = 0
        for entry in outcome.values():
            timely, late, lost, hours = entry[method]
            require(
                timely <= prior
                and lost >= misses
                and timely + late + lost == goal
                and hours >= late
            )
            prior, misses = timely, lost
    return {
        "oracle": goal,
        "none": watched - goal,
        "ambiguous": unclear,
        "delay": outcome,
    }


def rotations(profiles, n, observed):
    variants = {}
    for period in (2, 10):
        for offset in range(period):
            paths = Counter()
            excluded = frozenset(i for i in range(1, n + 1) if i % period == offset)
            groups = {}
            for (group, allowed, cap), weight in profiles.items():
                if group not in groups:
                    groups[group] = decisions(prepare(group, n), 6000, excluded)
                paths[possible(groups[group][cap], allowed)] += weight
            row = summarize(paths, (HOURS,))["never"]
            if offset == 0:
                label = "6000-even" if period == 2 else "6000-tenth"
                require(row == observed[label]["delay"]["never"])
            variants[f"{period}-{offset}"] = {
                "oracle": sum(c for (goal, _), c in paths.items() if goal),
                **row,
            }
    return variants


def report():
    source = baseline.TARGET.read_bytes()
    require(hashlib.sha256(source).hexdigest() == PIN)
    old = json.loads(source)
    history = src.RESULT.read_bytes()
    require(hashlib.sha256(history).hexdigest() == old["source_sha256"])
    result = {"baseline_sha256": PIN, "columns": LABELS, "paired": PAIR, "samples": {}}
    for sample, hist in json.loads(history)["histograms"].items():
        profiles = Counter()
        products = Counter()
        for group, users in src.watches(sample, hist):
            products[group] += 1
            profiles.update((group, bitmask(times), cap) for times, cap in users)
        result["samples"][sample] = {}
        for n in (4, 64, 512):
            origin = old["samples"][sample][str(n)]
            costs = Counter()
            for group, count in products.items():
                for key, value in prepare(group, n).costs.items():
                    costs[key] += count * value
            require(costs["rawBytes"] == origin["once"]["rawBytes"])
            require(costs["bytes2"] == origin["once"]["keptBytes"])
            result["samples"][sample][str(n)] = {
                "once": dict(costs),
                "cases": {
                    c: analyze(profiles, n, c, o) for c, o in origin["contexts"].items()
                },
            }
            if sample == "nov10":
                row = result["samples"][sample][str(n)]
                row["posthoc"] = rotations(profiles, n, row["cases"])
    return result


def canonical(out):
    return (json.dumps(out, sort_keys=True, indent=2) + "\n").encode()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--record", action="store_true")
    args = cli.parse_args()
    data = report()
    if args.record:
        TARGET.write_bytes(canonical(data))
    require(TARGET.read_bytes() == canonical(data))
    for n, row in data["samples"]["nov10"].items():
        print(n, row["once"], row["cases"]["6000-even"]["delay"]["never"])
