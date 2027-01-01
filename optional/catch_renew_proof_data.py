"""Replay an item-level clock against quantity changes and network-wide receipt ticks."""

import argparse
import json
from collections import Counter
from itertools import combinations_with_replacement, pairwise
from pathlib import Path

from . import catch_renew_unitbell_data as bikes

OUT = bikes.ROOT / "results/catch-renew-proof-data.json"
PLAN = bikes.ROOT / "research/catch-renew-proof-data-plan.ko.md"
PIN = "7bb9c56e4d25a027430c345029059f240219cf43ac55bfe757e5c14ea199d69a"
LAGS = (1, 2, 4)
BUDGETS = (0, 10, 15, 20, 25, 30, 35)
GROUPS = ("four", "fiveToSeven", "eightPlus")
SCORES = ("supported", "unsupported")


def need(ok):
    if not ok:
        raise ValueError("Inconsistent scoped clock evidence")


def prev_times(stations):
    """Index valid reports across the network without retaining names."""
    freq = Counter(
        t
        for records in stations.values()
        for t, (n, _) in records.items()
        if n is not None
    )
    times = sorted(freq)
    return {b: (a, freq[a]) for a, b in pairwise(times)}


def latest_other(index, records, anchor, when):
    # Ignore reports of the masked station, including ties when it is the sole source.
    while when in index:
        when, n = index[when]
        if when <= anchor:
            break
        if n > 1 or when not in records or records[when][0] is None:
            return when
    return anchor


def histories(stations):
    """Count overlapping probes. Future target values are used only to score."""
    index = prev_times(stations)
    starts = 0
    hist = {k: Counter() for k in LAGS}
    for records in stations.values():
        rows = sorted((t, r[0]) for t, r in records.items())
        for run in bikes.segments(rows, 15, False):
            changed = None
            for i, (now, qty) in enumerate(run):
                if i == 0 or run[i - 1][1] != qty:
                    changed = now
                if qty < 4:
                    continue
                starts += 1
                for lag in LAGS:
                    j = i + lag
                    if j >= len(run):
                        break
                    end, n = run[j]
                    # The endpoint is scored only after deciding on pre-arrival data.
                    seen = latest_other(index, records, now, end)
                    recovered = n >= 4 and any(run[g][1] < 4 for g in range(i + 1, j))
                    hist[lag][
                        qty,
                        end - now,
                        end - seen < 20,
                        end - changed < 20,
                        n >= 4,
                        recovered,
                    ] += 1
    return starts, hist


def zero():
    return dict.fromkeys(SCORES, 0)


def score(hist):
    bands = {name: {str(t): zero() for t in BUDGETS} for name in GROUPS}
    row = {
        "total": zero(),
        "relay": zero(),
        "changed": zero(),
        "recovered": 0,
        "bands": bands,
        "quantity": {},
    }
    for (qty, age, relay, change, ok, recovered), count in hist.items():
        bucket = 0 if qty == 4 else 1 if qty < 8 else 2
        key = SCORES[0 if ok else 1]
        row["quantity"].setdefault(str(qty), zero())[key] += count
        row["total"][key] += count
        row["recovered"] += count * int(recovered)
        row["relay"][key] += count * int(relay)
        row["changed"][key] += count * int(change)
        for t in BUDGETS:
            if age < t:
                bands[GROUPS[bucket]][str(t)][key] += count
    row["fixed"] = {str(t): apply(row, [t] * 3) for t in BUDGETS}
    return row


def apply(row, limits):
    cells = [
        row["bands"][name][str(limit)]
        for name, limit in zip(GROUPS, limits, strict=True)
    ]
    return {key: sum(z[key] for z in cells) for key in SCORES}


def choose(row):
    minimum = row["fixed"]["20"]["supported"]
    candidates = []
    for limits in combinations_with_replacement(BUDGETS, 3):
        z = apply(row, limits)
        if z["supported"] >= minimum:
            candidates.append((z["unsupported"], -z["supported"], sum(limits), limits))
    return list(min(candidates)[-1])


def thresholds(row):
    """Descending quantity cutoffs, including the policy that always defers."""
    counts = row["quantity"]
    top = max(map(int, counts))
    values = {top + 1: zero()}
    for q in range(top, 3, -1):
        values[q] = {
            k: values[q + 1][k] + counts.get(str(q), zero())[k] for k in SCORES
        }
    return values


def match(candidates, kept):
    """Post hoc comparison. Draw a uniform subset of the tied boundary group."""
    last = zero()
    for threshold, after in candidates.items():
        old = sum(last.values())
        if old < kept <= sum(after.values()):
            n = sum(after.values()) - old
            take = kept - old
            wrong = last["unsupported"] * n + take * (
                after["unsupported"] - last["unsupported"]
            )
            return {
                "threshold": threshold,
                "from": n,
                "take": take,
                "unsupportedNumerator": wrong,
            }
        last = after
    raise ValueError("Cannot match requested coverage")


def stronger(periods):
    """Additional controls specified after seeing initial results. No test labels for tuning."""
    training = periods["202407"]["probe"]["2"]
    minimum = training["fixed"]["20"]["supported"]

    def pick(values):
        return min(
            (count["unsupported"], -count["supported"], key)
            for key, count in values.items()
            if count["supported"] >= minimum
        )[-1]

    def fixed(row):
        return {t: row["fixed"][str(t)] for t in BUDGETS}

    ttl = pick(fixed(training))
    cutoff = pick(thresholds(training))
    out = {"minutes": ttl, "bikes": cutoff, "evaluation": {}}
    for name, block in periods.items():
        row = block["probe"]["2"]
        qty = thresholds(row)
        kept = sum(row["variable"].values())
        out["evaluation"][name] = {
            "fixed": fixed(row)[ttl],
            "quantity": qty.get(cutoff, zero()),
            "eight": qty.get(8, zero()),
            "kept": kept,
            "matchedTime": match(fixed(row), kept),
            "matchedQuantity": match(qty, kept),
        }
    return out


def month(stations):
    starts, bins = histories(stations)
    rows = {}
    for lag, hist in bins.items():
        row = score(hist)
        row["unresolved"] = starts - sum(row["total"].values())
        rows[str(lag)] = row
    return {"starts": starts, "probe": rows}


def source():
    blob = Path(__file__).read_bytes()
    pin = f'PIN = "{PIN}"'.encode()
    need(blob.count(pin) == 1)
    return {
        "script": bikes.digest(blob.replace(pin, b'PIN = ""')),
        "plan": bikes.digest(PLAN.read_bytes()),
        "prior": bikes.PIN,
        "inputs": bikes.MONTHS,
        "credit": "Dublin City Council, Dublinbikes API DCC. CC BY 4.0. Aggregated reports and simulated masked caches.",
        "license": "https://creativecommons.org/licenses/by/4.0/",
    }


def compute(root):
    old = bikes.read()["dublin"]
    periods = {}
    for name in bikes.MONTHS:
        stations, audit = bikes.stations(root, name)
        need(audit == old[name]["audit"])
        periods[name] = month(stations)
        del stations
    limits = choose(periods["202407"]["probe"]["2"])
    for value in periods.values():
        for row in value["probe"].values():
            row["variable"] = apply(row, limits)
    return validate(
        {
            "source": source(),
            "minutes": limits,
            "periods": periods,
            "additional": stronger(periods),
        }
    )


def validate(obj):
    need(obj["source"] == source())
    prior = bikes.read()["dublin"]
    periods = obj["periods"]
    need(periods.keys() == prior.keys())
    need(obj["additional"] == stronger(periods))
    limits = obj["minutes"]
    need(limits == choose(periods["202407"]["probe"]["2"]))
    bikes.base.natural(periods)
    for name, block in periods.items():
        need(block["starts"] == prior[name]["bikes"]["counts"]["4"]["enough"])
        need(block["probe"].keys() == set(map(str, LAGS)))
        missed = 0
        for lag in LAGS:
            r = block["probe"][str(lag)]
            need(r["unresolved"] >= missed)
            missed = r["unresolved"]
            need(sum(r["total"].values()) + missed == block["starts"])
            need(thresholds(r)[4] == r["total"])
            need(r["recovered"] <= r["total"]["supported"])
            if lag == 1:
                need(not r["recovered"])
            need(r["variable"] == apply(r, limits))
            for t in BUDGETS:
                need(r["fixed"][str(t)] == apply(r, [t] * 3))
                if t <= lag * 5:
                    need(r["fixed"][str(t)] == zero())
                if t > lag * 15:
                    need(r["fixed"][str(t)] == r["total"])
            for key in SCORES:
                need(
                    r["changed"][key]
                    <= r["fixed"]["20"][key]
                    <= r["relay"][key]
                    <= r["total"][key]
                )
                need(r["variable"][key] <= r["total"][key])
                for g in GROUPS:
                    z = [r["bands"][g][str(t)][key] for t in BUDGETS]
                    need(z == sorted(z))
    return obj


def read():
    blob = OUT.read_bytes()
    need(bikes.digest(blob) == PIN)
    return validate(json.loads(blob))


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--replay", action="store_true")
    parser.add_argument("--archives", type=Path, default=bikes.ROOT / "artifacts")
    args = parser.parse_args()
    obj = read()
    if args.replay:
        need(compute(args.archives) == obj)
    for name, value in obj["periods"].items():
        row = value["probe"]["2"]
        print(name, "20 minutes", row["fixed"]["20"], obj["minutes"], row["variable"])


if __name__ == "__main__":
    main()
