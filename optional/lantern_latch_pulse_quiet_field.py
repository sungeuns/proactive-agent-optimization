"""Offline proxy for recovery from 32 observations or 32 observed price changes."""

import argparse
import hashlib
import json
from array import array
from collections import defaultdict

from tools.lantern_latch_pulse import WINDOW
from tools.sale_times import require, unique

from . import directory_history as prices
from . import url_history as source

ROOT = prices.ROOT
OUT = ROOT / "results/measured/lantern-latch-pulse-quiet-field.json"
PLAN = ROOT / "research/lantern-latch-pulse-quiet-field-plan.ko.md"
PLAN_SHA = "65c4d74a3fa5dfd35f770e4f2ee1ba4bf73274f1969ef9a876a418e6d01a30a9"
PIN = "07eb527a9bdae7d1599d64fdad4244cb271a2adff2f874c2ba02899d822131a5"
ANCHOR = 14
WIDTHS = (1, 2, 10, 100)
LAGS = (32, 35, 60, 66)
DATA = {
    "pricecatcher": (24, LAGS, source.daily),
    "appliances": (6, LAGS + (90, 180, 240), prices.appliances),
}
CREDIT = {
    "license": "https://creativecommons.org/licenses/by/4.0/",
    "changes": "Selected positive synchronized price observations and aggregated simulated recovery windows. No sale periods or delivery outcomes.",
    "pricecatcher": {
        "authors": "KPDN and DOSM, Malaysia",
        "source": "https://data.gov.my/data-catalogue/pricecatcher",
        "months_sha256": source.PINS,
    },
    "appliances": {
        "authors": "Nikolay Bazenkov, Marina Sandomirskaia, Maria Kuznetsova",
        "source": "https://data.mendeley.com/datasets/wt93jy5f2x/2",
        "tables_sha256": prices.ONLINE,
    },
}
FIELDS = (
    "groups",
    "watches",
    "elapsed_hours_sum",
    "elapsed_hours_max",
    "observation_slots",
    "change_slots",
    "observations_fit",
    "changes_fit",
    "full_history_fit",
    "current_starts",
    "reentries",
    "snapshot_found",
)
RECOVERY = ("observations", "changes", "observations_tail", "changes_tail")


def canonical(doc):
    return (json.dumps(doc, sort_keys=True, separators=(",", ":")) + "\n").encode()


def cohorts(stream, length):
    """Keep matching observation times, never substitute prices on missing dates."""
    paths = defaultdict(dict)
    total = populated = ticks = 0
    for t, shops in enumerate(stream):
        ticks += 1
        populated += bool(shops)
        for shop, items in shops.items():
            total += len(items)
            rows = paths[shop]
            for item, amount in items.items():
                if item not in rows:
                    rows[item] = (0, array("I"))
                mask, values = rows[item]
                if len(values) < length:
                    values.append(amount)
                    rows[item] = (mask | (1 << t), values)
    selected = defaultdict(list)
    for shop, rows in paths.items():
        for item in sorted(rows):
            mask, values = rows[item]
            if len(values) == length:
                selected[shop, mask].append(values)
    return {
        "source_prices": total,
        "ticks": ticks,
        "populated_ticks": populated,
        "source_watches": sum(map(len, paths.values())),
        "selected_watches": sum(map(len, selected.values())),
        "synchronized_sets": len(selected),
        "largest_set": max(map(len, selected.values()), default=0),
        "observations_per_watch": length,
    }, selected


def empty():
    return dict.fromkeys(FIELDS, 0) | {
        name: {"exact_start": 0, "reentries_missed": 0} for name in RECOVERY
    }


def add(result, block, lag, hours):
    """All publishers see the same export at every observed time of this block."""
    end = ANCHOR + lag
    steps = [
        t
        for t in range(ANCHOR + 1, end + 1)
        if any(row[t] != row[t - 1] for row in block)
    ]
    result["groups"] += 1
    result["watches"] += len(block)
    result["elapsed_hours_sum"] += hours
    result["elapsed_hours_max"] = max(hours, result["elapsed_hours_max"])
    result["observation_slots"] += lag
    result["change_slots"] += len(steps)
    result["observations_fit"] += lag <= WINDOW
    result["changes_fit"] += len(steps) <= WINDOW
    result["full_history_fit"] += 1
    for row in block:
        cap = row[0] * 95 // 100
        if row[end] > cap:
            continue
        # A true start crosses the cap, so it must occur at a changed step.
        start = next((t for t in reversed(steps) if row[t - 1] > cap >= row[t]), None)
        if start is None:
            continue
        reentry = row[ANCHOR] <= cap
        result["current_starts"] += 1
        result["reentries"] += reentry
        result["snapshot_found"] += not reentry
        recovered = {
            "observations": lag <= WINDOW,
            "changes": len(steps) <= WINDOW,
            "observations_tail": start > end - WINDOW,
            "changes_tail": start >= steps[-WINDOW:][0],
        }
        for name, exact in recovered.items():
            result[name]["exact_start"] += exact
            result[name]["reentries_missed"] += reentry and not exact


def analyze(stream, hours, lags):
    summary, groups = cohorts(stream, ANCHOR + 1 + max(lags))
    widths = {}
    for width in WIDTHS:
        results = {str(lag): empty() for lag in lags}
        for (_, mask), rows in groups.items():
            if len(rows) < width:
                continue
            ticks = [i for i in range(mask.bit_length()) if mask >> i & 1]
            for first in range(0, len(rows) - width + 1, width):
                block = rows[first : first + width]
                for lag in lags:
                    elapsed = ticks[ANCHOR + lag] - ticks[ANCHOR]
                    add(results[str(lag)], block, lag, elapsed * hours)
        widths[str(width)] = results
    return {"support": summary, "widths": widths}


def report():
    return {
        "credit": CREDIT,
        "plan_sha256": PLAN_SHA,
        "window": WINDOW,
        "panels": {
            key: analyze(reader(), hours, lags)
            for key, (hours, lags, reader) in DATA.items()
        },
    }


def validate(doc):
    require(set(doc) == {"credit", "plan_sha256", "window", "panels"})
    require(
        doc["plan_sha256"] == PLAN_SHA == hashlib.sha256(PLAN.read_bytes()).hexdigest()
    )
    require(doc["credit"] == CREDIT and doc["window"] == WINDOW == 32)
    require(doc["panels"].keys() == DATA.keys())
    for name, (hours, lags, _) in DATA.items():
        panel = doc["panels"][name]
        support = panel["support"]
        require(all(type(v) is int and v > 0 for v in support.values()))
        require(support["observations_per_watch"] == ANCHOR + 1 + max(lags))
        require(
            support["ticks"]
            >= support["populated_ticks"]
            >= support["observations_per_watch"]
        )
        require(
            support["source_watches"]
            >= support["selected_watches"]
            >= support["synchronized_sets"]
        )
        require(
            support["source_prices"]
            >= support["selected_watches"] * support["observations_per_watch"]
        )
        require(set(panel["widths"]) == set(map(str, WIDTHS)))
        for width in WIDTHS:
            rows = panel["widths"][str(width)]
            require(set(rows) == set(map(str, lags)))
            last_fit = groups = rows[str(lags[0])]["groups"]
            require((groups > 0) == (width <= support["largest_set"]))
            require(groups * width <= support["selected_watches"])
            if width == 1:
                require(groups == support["selected_watches"])
            for lag in lags:
                row = rows[str(lag)]
                require(row.keys() == empty().keys())
                require(all(type(row[k]) is int and row[k] >= 0 for k in FIELDS))
                require(row["groups"] == groups == row["full_history_fit"])
                require(row["watches"] == groups * width)
                require(row["observation_slots"] == groups * lag >= row["change_slots"])
                require(row["observations_fit"] == groups * (lag <= WINDOW))
                require(row["observations_fit"] <= row["changes_fit"] <= last_fit)
                last_fit = row["changes_fit"]
                require(
                    groups * hours * lag
                    <= row["elapsed_hours_sum"]
                    <= groups * row["elapsed_hours_max"]
                )
                starts, reentered = row["current_starts"], row["reentries"]
                require(row["snapshot_found"] + reentered == starts <= row["watches"])
                for method in RECOVERY:
                    r = row[method]
                    require(r.keys() == empty()[method].keys())
                    require(all(type(v) is int and v >= 0 for v in r.values()))
                    require(r["reentries_missed"] <= reentered)
                    require(
                        reentered - r["reentries_missed"]
                        <= r["exact_start"]
                        <= starts - r["reentries_missed"]
                    )
                    if row[method.removesuffix("_tail") + "_fit"] == groups:
                        require(r["exact_start"] == starts)
                for a, b in (
                    ("observations", "changes"),
                    ("observations", "observations_tail"),
                    ("observations_tail", "changes_tail"),
                    ("changes", "changes_tail"),
                ):
                    require(row[a]["exact_start"] <= row[b]["exact_start"])
                    require(row[a]["reentries_missed"] >= row[b]["reentries_missed"])
    return doc


def read():
    raw = OUT.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == PIN)
    doc = json.loads(raw, object_pairs_hook=unique)
    require(canonical(doc) == raw)
    return validate(doc)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    saved = read()
    if args.replay:
        require(canonical(report()) == canonical(saved))
    for name, panel in saved["panels"].items():
        for width in WIDTHS:
            for lag, row in panel["widths"][str(width)].items():
                if row["groups"]:
                    print(
                        name,
                        "width",
                        width,
                        "lag",
                        lag,
                        "change windows",
                        f"{row['changes_fit']}/{row['groups']}",
                        "missed reentries after snapshot fallback",
                        f"{row['changes']['reentries_missed']}/{row['reentries']}",
                    )
