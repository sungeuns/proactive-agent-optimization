"""Offline seller history retention. Only anonymous aggregate counts leave the local replay."""

import argparse
import json
from itertools import groupby, pairwise

from . import catch_renew_holdout as h

cal, check, encode = h.cal, h.check, h.encode
PLAN = cal.PLAN.with_name("catch-renew-retention-plan.ko.md")
FILE = cal.FILE.with_name("catch-renew-retention.json")
PIN = "87eb43ee1012ff14d97c5ad5ef10803140b5fce1ebe778009a838cabfb418521"
RESULT = "a61d0b3b8982d4d5e1c7d2555eb196e46ca498ef4452bd4ba081cb0aacc12f83"
DEPTHS = (1, 2, 3, 7)
BANDS = ("same", "different")
LABELS = ("hit", "outside", "unknown")
METHODS = (
    "first",
    "first_last",
    "quarter",
    *(f"tail_{k}" for k in DEPTHS),
    *(f"runs_{k}" for k in DEPTHS),
    "all",
    "runs_all",
    "latest_normal",
)


def empty():
    return {
        "support": 0,
        "eligible": 0,
        "outside": 0,
        "unknown": 0,
        "methods": {
            method: {"hit": 0, "outside": 0, "unknown": 0, "kept": 0, "missed": 0}
            for method in METHODS
        },
    }


def select(history, current):
    """History comes oldest first. The first non-discount seen in reverse is decisive."""
    return -next((v for v in reversed(history) if v <= 0), 0) > current


def policies(values, a, b, quarters):
    check(0 <= a < b < len(values) and values[a] > 0 and values[b] > 0)
    check(len(quarters) == 3 and a < quarters[2] < quarters[1] < quarters[0] < b)
    raw = values[a + 1 : b]
    runs = [price for price, _ in groupby(raw)]
    last = 0
    for price in raw:
        if price <= 0:
            last = price
    policies = {
        "first": raw[:1],
        "first_last": [raw[0], raw[-1]],
        "quarter": [values[i] for i in reversed(quarters)],
        "all": raw,
        "runs_all": runs,
        "latest_normal": [last] if last else [],
    }
    for k in DEPTHS:
        policies[f"tail_{k}"] = raw[-k:]
        policies[f"runs_{k}"] = runs[-k:]
    decisions = {
        name: (select(history, values[b]), len(history))
        for name, history in policies.items()
    }
    check(
        decisions["all"][0]
        == decisions["runs_all"][0]
        == decisions["latest_normal"][0]
        == h.seller(values, a, b)
    )
    return decisions


def score(cell, values, a, b, quarters):
    decisions = policies(values, a, b, quarters)
    label = h.label(values, a, b)
    cell["support"] += 1
    cell["eligible" if label == "hit" else label] += 1
    for method, (chosen, kept) in decisions.items():
        item = cell["methods"][method]
        item["kept"] += kept
        if chosen:
            item[label] += 1
        elif label == "hit":
            item["missed"] += 1


def extract(lab):
    paths, windows, audit = h.load_panel(lab)
    regions = {cc: {band: empty() for band in BANDS} for cc in cal.MARKETS}
    for key, values in paths.items():
        region = regions[cal.MARKETS[key % 8]]
        for a, b, quarters in windows:
            if values[a] > 0 and values[b] > 0:
                band = "same" if values[a] == values[b] else "different"
                score(region[band], values, a, b, quarters)
    return {"audit": audit, "regions": regions}


def replay():
    check(cal.digest(PLAN) == PIN)
    return {
        "plan": PIN,
        "panels": {name: extract(lab) for name, lab in h.PANEL.items()},
    }


def validate(cell):
    check(type(cell) is dict and cell.keys() == empty().keys())
    for key in ("eligible", "unknown", "outside", "support"):
        h.integer(cell[key], 0, 84000)
    n = cell["support"]
    check(cell["eligible"] + cell["outside"] + cell["unknown"] == n)
    methods = cell["methods"]
    check(type(methods) is dict and set(methods) == set(METHODS))
    full = methods["all"]
    for name, row in methods.items():
        check(type(row) is dict and set(row) == {*LABELS, "kept", "missed"})
        for label in (*LABELS, "missed"):
            h.integer(
                row[label],
                0,
                cell[label] if label in ("outside", "unknown") else cell["eligible"],
            )
        check(row["missed"] + row["hit"] == cell["eligible"])
        h.integer(row["kept"], 0, 138 * n)
        check(row["kept"] >= sum(row[f] for f in LABELS))
        if name not in ("first", "first_last", "quarter"):
            check(row["outside"] == 0)
        if name in ("all", "runs_all", "latest_normal"):
            check(row["missed"] == 0 and row["unknown"] == full["unknown"])
    check(methods["latest_normal"]["kept"] <= n)
    check(methods["first"]["kept"] == n)
    check(methods["first_last"]["kept"] == 2 * n)
    check(methods["quarter"]["kept"] == 3 * n)
    check(full["kept"] >= 11 * n)
    check(methods["runs_all"]["kept"] <= full["kept"])
    check(methods["tail_1"] == methods["runs_1"])
    for kind in ("runs", "tail"):
        rows = [methods[f"{kind}_{k}"] for k in DEPTHS]
        rows.append(methods["runs_all"] if kind == "runs" else full)
        for key in ("hit", "kept", "unknown"):
            check(all(a[key] <= b[key] for a, b in pairwise(rows)))
    for k in DEPTHS:
        tail, runs = methods[f"tail_{k}"], methods[f"runs_{k}"]
        check(tail["kept"] == k * n and n <= runs["kept"] <= tail["kept"])
        check(all(tail[key] <= runs[key] for key in ("hit", "unknown")))


def totals(regions):
    totals = {band: cal.combine([region[band] for region in regions]) for band in BANDS}
    totals["both"] = cal.combine(list(totals.values()))
    return totals


def report(doc):
    check(set(doc) == {"plan", "panels"} and doc["plan"] == cal.digest(PLAN) == PIN)
    check(doc["panels"].keys() == h.PANEL.keys())
    check(cal.digest(h.FILE) == h.RESULT)
    old = json.loads(h.FILE.read_bytes())["panels"]
    results = {}
    for name, lab in h.PANEL.items():
        check(cal.digest(lab.FILE) == lab.RESULT)
        archive = json.loads(lab.FILE.read_bytes())
        previous = archive["regions"]
        panel = doc["panels"][name]
        check(
            set(panel) == {"audit", "regions"}
            and encode(panel["audit"]) == encode(old[name]["audit"])
        )
        regions = panel["regions"]
        check(set(regions) == set(cal.MARKETS))
        for cc, region in regions.items():
            check(set(region) == set(BANDS))
            for band in BANDS:
                validate(region[band])
            baseline = cal.combine(previous[cc])
            changed = baseline["methods"]["changed"]
            same, different = region["same"], region["different"]
            check(
                same["eligible"] == baseline["same"]
                and different["eligible"] == changed["hit"]
            )
            check(different["outside"] == changed["outside"])
            merged = cal.combine([same, different])
            check(merged["outside"] + merged["eligible"] == baseline["active"])
            ref = old[name]["regions"][cc]
            for key in ("eligible", "unknown", "active"):
                check(
                    merged["support" if key == "active" else key]
                    == sum(q[key] for q in ref)
                )
            check(
                merged["methods"]["all"]["kept"]
                == sum(
                    q["active"] * (p["last"] - p["first"] - 1)
                    for q, p in zip(ref, archive["pairs"], strict=True)
                )
            )
            if lab is h.later:
                prior = baseline["methods"]["even_3"]
                check(merged["methods"]["quarter"]["hit"] == prior["hit"])
                check(merged["methods"]["quarter"]["outside"] == prior["outside"])
                check(same["methods"]["quarter"]["hit"] == prior["same"])
        results[name] = totals(list(regions.values()))
    results["all"] = cal.combine(list(results.values()))
    check(results["all"]["both"]["support"] == 84000)
    return results


def verify():
    check(cal.digest(FILE) == RESULT)
    return report(json.loads(FILE.read_bytes()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    summary = verify()
    if args.replay:
        check(encode(replay()) == FILE.read_bytes())
    print(json.dumps(summary, sort_keys=True))
