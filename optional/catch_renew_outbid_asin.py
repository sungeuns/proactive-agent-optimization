"""One fresh price check across two fixed offers. Historical, no merchant traffic."""

import argparse
import json
from collections import Counter
from hashlib import sha256
from pathlib import Path

from . import catch_renew_rival_asin as base
from .catch_renew_rival_asin import need

OUT = base.OUT.with_name("catch-renew-outbid-asin.json")
PIN = "727be7c2bbd538330eb0e9e0e3ddcd029f8c6c63c9561dcfac05f46dffbfa2e4"
HORIZONS = (1, 3, 7)
SPLITS = ("distinct", "tied")
# Each column is the freight component known by the watcher: zero, first, or now.
MODES = {
    "price": (0, 0),
    "memory": (1, 1),
    "A": (2, 1),
    "B": (1, 2),
    "both": (2, 2),
    "coldA": (2, 0),
    "coldB": (0, 2),
}
TRANSITIONS = [
    ("price", "memory"),
    ("price", "coldA"),
    ("price", "coldB"),
    ("price", "both"),
    ("memory", "A"),
    ("memory", "B"),
    ("memory", "both"),
    ("A", "both"),
    ("B", "both"),
    ("coldA", "both"),
    ("coldB", "both"),
]
OUTCOMES = ("A", "B", "-")
POP = (
    "pairs",
    "opportunities",
    "Aonly",
    "Bonly",
    "bothUnder",
    "equalNow",
    "equalUnder",
    "differentFeesAtStart",
    "differentFeesNow",
    "feeA",
    "feeB",
    "feeAB",
    "feeChanged",
    "feeChangedOpportunity",
    "feeOnlyOpportunity",
    "feeChangedThenReturned",
    "itemChanged",
    "bestSavingCents",
    "strictlyBestA",
    "strictlyBestB",
)
COST = (
    "checks",
    "selectA",
    "selectB",
    "predictedTie",
    "hitA",
    "hitB",
    "hit",
    "miss",
    "wrongPrice",
    "underquoted",
    "overquoted",
    "wrongPriceHit",
    "wrongPriceCents",
    "predictedAbove",
    "hitDespiteForecast",
    "rejectedDespiteForecast",
    "notCheapest",
    "excessCents",
    "hitNotCheapest",
    "hitExcessCents",
    "savingCents",
    "missSavingCents",
    "missFeeChanged",
)


def prior():
    raw = base.OUT.read_bytes()
    need(sha256(raw).hexdigest() == base.PIN)
    d = json.loads(raw)
    base.validate(d)
    return d


def credit():
    return base.credit() | {
        "panel": base.PIN,
        "reader": sha256(Path(base.__file__).read_bytes()).hexdigest(),
        "note": "Same fixed ASIN and delivery scope, complete eight-slot pairs only. One hypothetical guest price check per policy and horizon. No actual cart calls or price rows.",
    }


def report():
    return {
        "population": Counter(dict.fromkeys(POP, 0)),
        "policy": {k: Counter(dict.fromkeys(COST, 0)) for k in MODES},
        "switch": {
            f"{a}/{b}": Counter(
                dict.fromkeys(
                    [i + j for i in OUTCOMES for j in OUTCOMES] + ["toA", "toB"], 0
                )
            )
            for a, b in TRANSITIONS
        },
    }


def quote(first, current, mode):
    sources = ((0, 0), (first[0][1], first[1][1]), (current[0][1], current[1][1]))
    a, b = MODES[mode]
    p = current[0][0] + sources[a][0]
    q = current[1][0] + sources[b][1]
    return int(q < p), min(p, q), p == q


def review(out, first, current, reverted=False):
    """Selection uses only advertised inputs. True total is checked next for the winner."""
    initial = sum(first[0])
    need(initial <= sum(first[1]))
    totals = tuple(map(sum, current))
    best = min(totals)
    possible = best < initial
    fee_a = first[0][1] != current[0][1]
    fee_b = first[1][1] != current[1][1]
    item_changed = any(x[0] != y[0] for x, y in zip(first, current, strict=True))
    pop = out["population"]
    pop["pairs"] += 1
    pop["opportunities"] += possible
    pop["Aonly"] += totals[0] < initial <= totals[1]
    pop["Bonly"] += totals[1] < initial <= totals[0]
    pop["bothUnder"] += max(totals) < initial
    pop["equalNow"] += totals[0] == totals[1]
    pop["equalUnder"] += totals[0] == totals[1] and possible
    pop["strictlyBestA"] += possible and totals[0] < totals[1]
    pop["strictlyBestB"] += possible and totals[1] < totals[0]
    pop["differentFeesAtStart"] += first[0][1] != first[1][1]
    pop["differentFeesNow"] += current[0][1] != current[1][1]
    pop["feeA"] += fee_a
    pop["feeB"] += fee_b
    pop["feeAB"] += fee_a and fee_b
    pop["feeChanged"] += fee_a or fee_b
    pop["feeChangedOpportunity"] += possible and (fee_a or fee_b)
    pop["feeOnlyOpportunity"] += possible and not item_changed
    pop["feeChangedThenReturned"] += reverted and not (fee_a or fee_b)
    pop["itemChanged"] += item_changed
    pop["bestSavingCents"] += max(0, initial - best)
    decisions = {}
    for k, p in out["policy"].items():
        index, estimated, tie = quote(first, current, k)
        amount = totals[index]
        hit = amount < initial
        missed = possible and not hit
        who = "AB"[index]
        decisions[k] = (who, who if hit else "-")
        p["checks"] += 1
        p["select" + who] += 1
        p["predictedTie"] += tie
        p["hit" + who] += hit
        p["hit"] += hit
        p["miss"] += missed
        p["wrongPrice"] += amount != estimated
        p["underquoted"] += estimated < amount
        p["overquoted"] += estimated > amount
        p["wrongPriceHit"] += hit and amount != estimated
        p["wrongPriceCents"] += abs(amount - estimated)
        p["predictedAbove"] += estimated >= initial
        p["hitDespiteForecast"] += hit and estimated >= initial
        p["rejectedDespiteForecast"] += not hit and estimated < initial
        p["notCheapest"] += amount > best
        p["excessCents"] += amount - best
        p["hitNotCheapest"] += hit and amount > best
        p["hitExcessCents"] += (amount - best) * hit
        p["savingCents"] += max(0, initial - amount)
        p["missSavingCents"] += (initial - best) * missed
        p["missFeeChanged"] += missed and (fee_a or fee_b)
    for a, b in TRANSITIONS:
        r = out["switch"][f"{a}/{b}"]
        i, x = decisions[a]
        j, y = decisions[b]
        r[x + y] += 1
        if i != j:
            r["to" + j] += 1


def combine(parts):
    total = report()
    for p in parts:
        total["population"].update(p["population"])
        for kind in ("policy", "switch"):
            for key in total[kind]:
                total[kind][key].update(p[kind][key])
    return total


def measure():
    cases = {str(h): {s: report() for s in SPLITS} for h in HORIZONS}
    product = Counter(
        productsWithChance=0, largestChance=0, productsWithChurn=0, largestChurn=0
    )
    for slots in base.archive.products():
        chance = churn = 0
        for start in base.BLOCKS:
            if start not in slots:
                continue
            keys = base.pair(slots[start][1])
            if keys is None:
                continue
            totals, status = base.follow(slots, start, keys)
            if status != "full":
                continue
            rows = [
                tuple(slots[t][1][k][:2] for k in keys) for t in range(start, start + 8)
            ]
            need(totals == [tuple(map(sum, row)) for row in rows])
            label = "tied" if totals[0][0] == totals[0][1] else "distinct"
            fees = [(a[1], b[1]) for a, b in rows]
            chance += min(totals[-1]) < totals[0][0]
            churn += fees[-1] != fees[0]
            for h in HORIZONS:
                review(
                    cases[str(h)][label],
                    rows[0],
                    rows[h],
                    any(f != fees[0] for f in fees[1:h]),
                )
        product["productsWithChance"] += bool(chance)
        product["productsWithChurn"] += bool(churn)
        product["largestChance"] = max(product["largestChance"], chance)
        product["largestChurn"] = max(product["largestChurn"], churn)
    return {"source": credit(), "cases": cases, "productsAtSeven": product}


def integers(d, fields):
    need(set(d) == set(fields) and all(type(v) is int and v >= 0 for v in d.values()))


def check_case(case):
    d = case["population"]
    integers(d, POP)
    count = d["pairs"]
    hits = d["opportunities"]
    need(count >= hits == d["Aonly"] + d["Bonly"] + d["bothUnder"])
    need(hits == d["strictlyBestA"] + d["strictlyBestB"] + d["equalUnder"])
    need(d["equalUnder"] <= min(d["bothUnder"], d["equalNow"]))
    need(d["feeChanged"] == d["feeA"] + d["feeB"] - d["feeAB"])
    need(d["feeChanged"] + d["feeChangedThenReturned"] <= count)
    need(
        d["feeOnlyOpportunity"]
        <= d["feeChangedOpportunity"]
        <= min(d["feeChanged"], hits)
    )
    policies = case["policy"]
    need(set(policies) == set(MODES))
    for p in policies.values():
        integers(p, COST)
        need(p["checks"] == p["selectA"] + p["selectB"] == count)
        need(p["hitA"] + p["hitB"] == p["hit"] == hits - p["miss"])
        need(p["wrongPrice"] == p["underquoted"] + p["overquoted"] <= count)
        need(
            p["hit"]
            == count
            - p["predictedAbove"]
            + p["hitDespiteForecast"]
            - p["rejectedDespiteForecast"]
        )
        need(
            p["savingCents"] + p["hitExcessCents"] + p["missSavingCents"]
            == d["bestSavingCents"]
        )
        need(p["missFeeChanged"] <= p["miss"] <= p["notCheapest"] <= p["excessCents"])
        need(p["hitNotCheapest"] <= p["hitExcessCents"] <= p["excessCents"])
    need(
        policies["both"]["hit"] == hits
        and policies["both"]["hitA"] == d["strictlyBestA"] + d["equalUnder"]
    )
    need(not policies["both"]["wrongPrice"] and not policies["both"]["notCheapest"])
    for name in ("A", "B", "memory"):
        p = policies[name]
        need(p["missFeeChanged"] == p["miss"] and p["wrongPrice"] <= d["feeChanged"])
    need(set(case["switch"]) == {f"{a}/{b}" for a, b in TRANSITIONS})
    for path, tab in case["switch"].items():
        integers(tab, [i + j for i in OUTCOMES for j in OUTCOMES] + ["toA", "toB"])
        old, new = [policies[n] for n in path.split("/")]
        need(old["selectA"] + tab["toA"] - tab["toB"] == new["selectA"])
        for label in OUTCOMES:
            need(
                sum(tab[label + x] for x in OUTCOMES)
                == (count - old["hit"] if label == "-" else old["hit" + label])
            )
            need(
                sum(tab[x + label] for x in OUTCOMES)
                == (count - new["hit"] if label == "-" else new["hit" + label])
            )


def validate(result):
    old = prior()
    need(result["source"] == credit())
    need(set(result["cases"]) == set(map(str, HORIZONS)))
    counts = None
    for cases in result["cases"].values():
        need(set(cases) == set(SPLITS))
        for split in cases.values():
            check_case(split)
        n = [cases[k]["population"]["pairs"] for k in SPLITS]
        need(sum(n) == old["censor"]["full"] and (counts is None or counts == n))
        counts = n
    totals = combine(result["cases"]["7"].values())["population"]
    prod = result["productsAtSeven"]
    integers(
        prod,
        ("productsWithChance", "productsWithChurn", "largestChance", "largestChurn"),
    )
    for label, key in (("Chance", "opportunities"), ("Churn", "feeChanged")):
        n = prod["productsWith" + label]
        largest = prod["largest" + label]
        need(
            n <= old["population"]["products"] and largest <= totals[key] <= n * largest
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
        need(data == measure())
    totals = combine(data["cases"]["7"].values())
    print(
        "Fixed ASINs",
        totals["population"]["pairs"],
        "reviews",
        totals["population"]["opportunities"],
        "current lower totals",
    )


if __name__ == "__main__":
    main()
