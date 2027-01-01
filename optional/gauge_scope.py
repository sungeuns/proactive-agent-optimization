"""Offline cart sampling study. No probe ever authorizes an unverified quote."""

import argparse
import json
from collections import Counter, defaultdict
from fractions import Fraction
from hashlib import sha256
from itertools import pairwise
from math import comb
from typing import NamedTuple

from optional import still_scope as base
from tools.sale_times import require, unique

PLAN = base.ROOT / "research/gauge-scope-plan.ko.md"
SUPPLEMENT = base.ROOT / "research/gauge-scope-budget-plan.ko.md"
OUT = base.ROOT / "results/gauge-scope.json"
GROUPS = ("sku", "price", "class", "fee", "classFee", "classPrice")
POLICIES = [f"{key}-{side}" for key in ("fixed", *GROUPS) for side in ("first", "last")]


class Item(NamedTuple):
    sku: str
    unit: int
    fee: int
    member: bool


class Block(NamedTuple):
    previous: tuple[Item, ...]
    changed: frozenset[str]
    entered: frozenset[str]


def band(item):
    return (item.unit + item.fee + 499) // 500


def compare(before, after, same_band):
    previous, changed, entered = [], set(), set()
    require(before.keys() == after.keys())
    for sku, a in before.items():
        b = after[sku]
        if a is None or b is None or a.unit != b.unit:
            continue
        if same_band and band(a) != band(b):
            continue
        previous.append(a)
        if a.fee != b.fee:
            changed.add(sku)
            # Post-hoc threshold diagnostic, unavailable to the sampling policies.
            if a.unit + a.fee > 10000 >= b.unit + b.fee:
                entered.add(sku)
    return Block(tuple(previous), frozenset(changed), frozenset(entered))


def histories():
    for name in base.PRIMARY:
        for shop in base.source(name)["stores"]:
            series = base.tracks(shop)
            for code in base.CODES:
                frames = []
                for i in range(len(shop["steps"])):
                    frame = {}
                    for sku in base.SKUS:
                        obs = series[code, sku][i]
                        frame[sku] = (
                            Item(sku, *obs.cart, obs.signals["class"][1])
                            if obs.cart
                            else None
                        )
                    frames.append(frame)
                yield from pairwise(frames)


def sparse():
    data = base.source("zone-sparse")
    require(data["orders"] == 0)
    frames = []
    for case in data["cases"]:
        t = case["snapshot"]
        frame = {}
        for row, signal, quote in zip(
            t["items"], case["public"], case["quotes"], strict=True
        ):
            sku, amount, member = row
            fee = t["special" if member else "normal"]
            require(type(member) is bool and sku not in frame)
            require(signal == [sku, amount] and quote[:2] == signal)
            require(int(quote[2]) == int(amount) + fee and int(quote[3]) == fee)
            frame[sku] = Item(sku, int(amount), fee, member)
        require(len(frame) == 100)
        frames.append(frame)
    return [compare(a, b, False) for a, b in pairwise(frames)]


def groups(previous, policy, budget):
    """Use only the prior snapshot of publicly eligible SKUs, never changed labels."""
    key, side = policy.split("-")
    require(policy in POLICIES and 1 <= budget <= len(previous))
    if key == "fixed":
        seq = sorted(previous, reverse=side == "last")
        return [[x] for x in seq[:budget]]
    bins = defaultdict(list)
    for x in previous:
        kind = x.member if key in ("class", "classPrice", "classFee") else None
        fee = x.fee if key in ("fee", "classFee") else None
        bins[kind, fee].append(x)
    rank = (
        (lambda x: (x.unit, x.sku))
        if key in ("price", "classPrice")
        else (lambda x: x.sku)
    )
    chunks = [sorted(values, key=rank) for values in bins.values()]
    while len(chunks) > budget:
        chunks.sort(key=lambda c: (len(c), c[0].sku))
        chunks[:2] = [sorted(chunks[0] + chunks[1], key=rank)]
    while len(chunks) < budget:
        chunks.sort(key=lambda c: (-len(c), c[0].sku))
        group = chunks.pop(0)
        m = len(group) // 2
        chunks.extend([group[:m], group[m:]])
    chunks.sort(key=lambda c: c[0].sku)
    return [g if side == "first" else g[::-1] for g in chunks]


def score(blocks, budget, policy):
    hits = singles = covered = extra = sampled = local_extra = local_found = 0
    block_entries = local_entries = 0
    for previous, changed, entered in blocks:
        k = min(budget, len(previous))
        if not k:
            continue
        checked = groups(previous, policy, k)
        found = [group for group in checked if group[0].sku in changed]
        sampled += len(found)
        if found:
            hits += 1
            singles += len(changed) == 1
            covered += len(changed)
            block_entries += len(entered)
            extra += len(previous) - k
            local_extra += sum(len(g) - 1 for g in found)
            local_found += sum(x.sku in changed for g in found for x in g)
            local_entries += sum(x.sku in entered for g in found for x in g)
    result = {
        "triggers": hits,
        "singleHits": singles,
        "probeChanges": sampled,
        "blockFound": covered,
        "blockExtra": extra,
        "blockEntries": block_entries,
    }
    if not policy.startswith("fixed-"):
        result.update(
            groupFound=local_found, groupExtra=local_extra, groupEntries=local_entries
        )
    return result


def uniform(blocks, budget):
    """Exact expected outcomes with equal probability over all size-k subsets."""
    result = Counter()
    for previous, changed, entered in blocks:
        n, c = len(previous), len(changed)
        if not n:
            continue
        k = min(budget, n)
        p = 1 - Fraction(comb(n - c, k), comb(n, k))
        result.update(
            {
                "triggers": p,
                "singleHits": p * (c == 1),
                "probeChanges": Fraction(k * c, n),
                "probeEntries": Fraction(k * len(entered), n),
                "blockFound": p * c,
                "blockExtra": p * (n - k),
                "blockEntries": p * len(entered),
            }
        )
    return {key: round(float(value), 6) for key, value in result.items()}


def follow_up(chunks, observed_changes, limit):
    """Rank candidates only by the first probe of each group, then alternate."""
    ranked = []
    for group_index, group in enumerate(chunks):
        missed = group[0].sku not in observed_changes
        for rank, item in enumerate(group[1:]):
            ranked.append((missed, rank, group_index, item.sku))
    return {entry[-1] for entry in sorted(ranked)[:limit]}


def fixed_total(blocks, policy):
    """Supplementary matched comparison with at most four distinct carts per block."""
    results = {"direct": Counter()}
    if not policy.startswith("fixed-"):
        results.update(alternating=Counter(), targeted=Counter())
    for previous, changed, entered in blocks:
        k = min(4, len(previous))
        if not k:
            continue
        selections = {"direct": {g[0].sku for g in groups(previous, policy, k)}}
        if "targeted" in results:
            chunks = groups(previous, policy, min(2, k))
            probes = {g[0].sku for g in chunks}
            remaining = k - len(probes)
            selections["alternating"] = probes | follow_up(chunks, set(), remaining)
            observed = probes & changed
            selections["targeted"] = probes | follow_up(chunks, observed, remaining)
        for mode, checked in selections.items():
            require(len(checked) == k)
            results[mode].update(
                carts=k, changes=len(checked & changed), entries=len(checked & entered)
            )
    return {mode: dict(values) for mode, values in results.items()}


def panel(blocks, full, extra=()):
    rows = {}
    for budget in (1, 2, 4, *extra, full):
        probes = sum(min(budget, len(b.previous)) for b in blocks)
        rows[str(budget)] = {
            "probes": probes,
            "uniformExpectation": uniform(blocks, budget),
            "policies": {p: score(blocks, budget, p) for p in POLICIES},
        }
    return {
        "blocks": len(blocks),
        "empty": sum(not b.previous for b in blocks),
        "affected": sum(bool(b.changed) for b in blocks),
        "singles": sum(len(b.changed) == 1 for b in blocks),
        "candidates": sum(len(b.previous) for b in blocks),
        "changes": sum(len(b.changed) for b in blocks),
        "entries": sum(len(b.entered) for b in blocks),
        "budgets": rows,
        "postHocFour": {p: fixed_total(blocks, p) for p in POLICIES},
    }


def controls(blocks):
    positive, negative = [], []
    skipped = 0
    for old, _, _ in blocks:
        before = {x.sku: x for x in old}
        negative.append(compare(before, before, True))
        for item in old:
            for delta in (1, -1):
                new = item._replace(fee=item.fee + delta)
                if new.fee >= 0 and band(new) == band(item):
                    trial = compare(before, before | {item.sku: new}, True)
                    require(trial.previous == old and trial.changed == {item.sku})
                    positive.append(trial)
                    break
            else:
                skipped += 1
    return {
        "skipped": skipped,
        "unchanged": panel(negative, 8),
        "singleEdit": panel(positive, 8),
    }


def build():
    pairs = list(histories())
    primary = [compare(a, b, True) for a, b in pairs]
    return {
        "plan": sha256(PLAN.read_bytes()).hexdigest(),
        "supplement": sha256(SUPPLEMENT.read_bytes()).hexdigest(),
        "inputs": {key: base.PINS[key] for key in (*base.PRIMARY, "zone-sparse")},
        "sameBand": panel(primary, 8),
        "sameUnit": panel([compare(a, b, False) for a, b in pairs], 8),
        "sparse": panel(sparse(), 100, (10, 25)),
        "synthetic": controls(primary),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    data = build()
    if args.write:
        with OUT.open("x") as out:
            json.dump(data, out, indent=2)
            out.write("\n")
    require(data == json.loads(OUT.read_bytes(), object_pairs_hook=unique))
    print("Verified", data["sameBand"]["changes"], "same-band fee changes")


if __name__ == "__main__":
    main()
