"""Shadow decisions to skip a simulated verification. Two fixed offers, one check at most."""

import argparse
import json
from collections import Counter
from hashlib import sha256
from pathlib import Path

from . import catch_renew_outbid_asin as prior
from .catch_renew_rival_asin import need

base = prior.base
OUT = prior.OUT.with_name("catch-renew-outbid-signal.json")
PIN = "4f5b95646f35bc6d04322aa631e0e1a73ff0cdd4b13a1d08a4575aec740d9e07"
SOURCES = ("price", "memory", "A", "B", "both")
RULES = ("every", "predicted", "floor")
FLAGS = ("bitA", "bitB", "bits", "down", "knownA", "knownB")
FIELDS = (
    "checks",
    "skips",
    "hits",
    "missedSkip",
    "missedChoice",
    "hitA",
    "hitB",
    "failed",
    "dearer",
    "extraCents",
    "lostCents",
)


def paths():
    return [f"{mode}/{rule}" for mode in SOURCES for rule in RULES] + list(FLAGS)


def report():
    return {name: Counter(dict.fromkeys(FIELDS, 0)) for name in paths()}


def choices(first, now):
    """No truth inputs beyond each policy's advertised prices, fees, and flags."""
    cap = sum(first[0])
    items = tuple(row[0] for row in now)
    fees = tuple(row[1] for row in now)
    need(min(fees) >= 0 and cap <= sum(first[1]))
    old = tuple(row[1] for row in first)
    total = tuple(map(sum, now))
    for source in SOURCES:
        winner, price, _ = prior.quote(first, now, source)
        floor = tuple(
            total[i] if j == 2 else items[i] for i, j in enumerate(prior.MODES[source])
        )
        yield source + "/every", winner
        yield source + "/predicted", winner if price < cap else None
        # If the top estimate fails a hard bound, consider its rival instead.
        alternative = 1 - winner
        yield (
            source + "/floor",
            winner
            if floor[winner] < cap
            else alternative
            if floor[alternative] < cap
            else None,
        )
    # A bit marks a deviation from the public reference fee. The agent knows
    # that fee but never sees the changed amount before choosing a seller.
    changed = tuple(fees[i] != old[i] for i in range(2))
    lower = tuple(fees[i] < old[i] for i in range(2))
    for name in FLAGS:
        bounds = list(items)
        exact = [False, False]
        for i in range(2):
            who = "AB"[i]
            if name == "known" + who:
                bounds[i] = total[i]
                exact[i] = True
            elif name in ("bit" + who, "bits") and not changed[i]:
                bounds[i] += old[i]
                exact[i] = True
            elif name == "down" and not lower[i]:
                bounds[i] += old[i]  # could have risen, not guaranteed to qualify
        options = [i for i in range(2) if bounds[i] < cap]
        # Guaranteed successes first. Rank uncertain alternatives by lower bound.
        yield (
            name,
            min(options, key=lambda i: (not exact[i], bounds[i], i), default=None),
        )


def review(rows, first, now):
    cap = sum(first[0])
    totals = tuple(map(sum, now))
    minimum = min(totals)
    possible = minimum < cap
    for name, i in choices(first, now):
        c = rows[name]
        if i is None:
            c["skips"] += 1
            c["missedSkip"] += possible
        else:
            c["checks"] += 1
            if totals[i] < cap:
                c["hits"] += 1
                c["hit" + "AB"[i]] += 1
                c["dearer"] += totals[i] > minimum
                c["extraCents"] += totals[i] - minimum
                continue
            c["failed"] += 1
            c["missedChoice"] += possible
        c["lostCents"] += max(0, cap - minimum)


def credit():
    return base.credit() | {
        "parent": prior.PIN,
        "reader": sha256(Path(prior.__file__).read_bytes()).hexdigest(),
        "note": "Same observed eight-slot pairs. Hypothetical checks, no calls. Aggregate counts only.",
    }


def measure():
    rows = report()
    bits = Counter(changedA=0, changedB=0, both=0, loweredA=0, loweredB=0)
    for slots in base.archive.products():
        for start in base.BLOCKS:
            if start not in slots:
                continue
            keys = base.pair(slots[start][1])
            if keys is None or base.follow(slots, start, keys)[1] != "full":
                continue
            first, now = [
                tuple(slots[t][1][key][:2] for key in keys) for t in (start, start + 7)
            ]
            for name, a, b in zip("AB", first, now, strict=True):
                bits["changed" + name] += a[1] != b[1]
                bits["lowered" + name] += b[1] < a[1]
            bits["both"] += all(a[1] != b[1] for a, b in zip(first, now, strict=True))
            review(rows, first, now)
    return {"source": credit(), "flags": bits, "policies": rows}


def validate(data):
    raw = prior.OUT.read_bytes()
    need(sha256(raw).hexdigest() == prior.PIN and data["source"] == credit())
    parent = json.loads(raw)
    prior.validate(parent)
    combined = prior.combine(parent["cases"]["7"].values())
    pop = combined["population"]
    bits = data["flags"]
    prior.integers(bits, ("changedA", "changedB", "loweredA", "loweredB", "both"))
    for s in "AB":
        need(bits["lowered" + s] <= bits["changed" + s] == pop["fee" + s])
    need(bits["both"] == pop["feeAB"])
    rows = data["policies"]
    need(set(rows) == set(paths()))
    for row in rows.values():
        prior.integers(row, FIELDS)
        need(row["checks"] + row["skips"] == pop["pairs"])
        need(row["hits"] + row["failed"] == row["checks"])
        need(row["hits"] == row["hitA"] + row["hitB"])
        missed = row["missedSkip"] + row["missedChoice"]
        need(row["hits"] + missed == pop["opportunities"])
        need(row["missedSkip"] <= row["skips"] and row["missedChoice"] <= row["failed"])
        need(row["dearer"] <= row["extraCents"] and missed <= row["lostCents"])
        need(row["extraCents"] + row["lostCents"] <= pop["bestSavingCents"])
    for name in SOURCES:
        old = combined["policy"][name]
        every, pred, floor = [rows[name + "/" + r] for r in RULES]
        need(every["checks"] == old["checks"] and every["hits"] == old["hit"])
        need(
            every["extraCents"] == old["hitExcessCents"]
            and every["lostCents"] == old["missSavingCents"]
        )
        need(
            pred["checks"] == old["checks"] - old["predictedAbove"]
            and pred["hits"] == old["hit"] - old["hitDespiteForecast"]
        )
        need(pred["failed"] == old["rejectedDespiteForecast"])
        need(floor["missedSkip"] == 0 and floor["hits"] >= every["hits"])
    for name in FLAGS:
        need(rows[name]["missedSkip"] == 0)
    for s in "AB":
        need(rows["known" + s]["checks"] == rows[s + "/floor"]["checks"])
        need(rows["known" + s]["missedChoice"] == 0)
    need(rows["bits"]["missedChoice"] <= bits["both"])
    need(
        rows["both/predicted"]["checks"]
        == rows["both/predicted"]["hits"]
        == pop["opportunities"]
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    raw = OUT.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    data = json.loads(raw)
    validate(data)
    if args.replay:
        need(measure() == data)
    bits = data["policies"]["bits"]
    print(
        "Two change flags",
        bits["checks"],
        "checks",
        bits["hits"],
        "verified improvements",
    )


if __name__ == "__main__":
    main()
