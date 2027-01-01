"""Check fair allocation expectations and disjoint enrollment periods against fixed quotas."""

import json
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from pathlib import Path

from . import catch_renew_firstcover_history_reserve as second

first, sim, need = second.first, second.sim, second.need
ROOT, FEE, FREE, GAP = second.ROOT, second.FEE, second.FREE, second.GAP
PLAN = ROOT / "research/catch-renew-firstcover-history-controls-plan.ko.md"
HEADROOM = (0, 1, 2, 50, 100, 200, 500, 1000)
SCOPES = ("all", "disjoint")
UNITS = 1000000


def pins():
    return {
        "plan": sim.SHA(PLAN),
        "source": sim.SHA(Path(__file__)),
        "parent": second.pins(),
    }


def mean_slots(n, r, k):
    """Return a lower bound in millionths of a restored offer."""
    need(0 <= r <= n and k >= 0)
    return min(k, n) * r * UNITS // n if n else 0


def witness(quote, t):
    # Construct the highest integer subtotal that could still incur shipping.
    candidate = min(quote, t - 1)
    required = second.necessary(quote, candidate, t)
    need(required == second.exposure(quote, t))
    return required


def blank():
    return {
        name: {
            "cells": 0,
            "free": 0,
            "exposed": 0,
            "recoverable": 0,
            "reserve": {str(h): 0 for h in HEADROOM},
            "places": {
                str(q): second.data(
                    "slots blindMicro screenedMicro original distance history"
                )
                for q in first.PERCENT
            },
        }
        for name in SCOPES
    }


def measure(group, quotes, values, reserves, selected):
    free = len(quotes)
    exposed = sum(x > 0 for x in reserves["0"])
    r = sum(x > 0 for x in values)
    group["cells"] += 1
    group["free"] += free
    group["exposed"] += exposed
    group["recoverable"] += r
    for key, items in reserves.items():
        group["reserve"][key] += sum(items)
    for rate, table in group["places"].items():
        n = free * int(rate) // 100
        table["slots"] += n
        table["blindMicro"] += mean_slots(free, r, n)
        table["screenedMicro"] += mean_slots(exposed, r, n)
        for rank, indices in selected[rate].items():
            table[rank] += sum(values[i] > 0 for i in indices)


def cohort(row, eligible, j, w, last):
    candidates, indices = second.make_offers(eligible, j, w)
    pairs = [
        (o, i) for o, i in zip(candidates, indices, strict=True) if o.goods >= FREE
    ]
    quotes = [o for o, i in pairs]
    selected = first.selections(quotes)
    reserves = {str(h): [witness(o.quote, FREE + h) for o in quotes] for h in HEADROOM}
    for lag in first.LAGS:
        t = j + GAP + lag
        if t >= last:
            continue
        required = [
            second.necessary(o.quote, first.later(eligible[i : i + w], t), FREE)
            for o, i in pairs
        ]
        target = row[str(lag)]
        measure(target["all"], quotes, required, reserves, selected)
        if j % (GAP + max(first.LAGS) + 1) == 0:
            measure(target["disjoint"], quotes, required, reserves, selected)


def analyze(tables):
    series = sim.project(tables)
    summary = {str(lag): blank() for lag in first.LAGS}
    for j in range(len(tables) - GAP - 1):
        eligible = [line for line in series if line[j] > 0]
        for w in sim.WIDTHS:
            cohort(summary, eligible, j, w, len(tables))
    return summary


def study(name, files, root):
    wool = name == "wool"
    stores = (1002, 1003) if wool else (0, 205)
    panels = {s: [] for s in stores}
    audits = {s: first.data.tally("rows badKey duplicates empty") for s in stores}
    for meta in files:
        parts, _ = first.data.panel(root, meta, wool, stores, audits)
        for s in stores:
            panels[s].append(parts[s])
    return {str(s): analyze(panels.pop(s)) for s in stores}


def capture(root):
    with ProcessPoolExecutor(max_workers=4, mp_context=get_context("spawn")) as pool:
        tasks = {
            k: pool.submit(study, k, v, root) for k, v in first.data.files().items()
        }
        return {"sources": pins(), "markets": {k: v.result() for k, v in tasks.items()}}


if __name__ == "__main__":
    print(
        json.dumps(capture(ROOT / "artifacts"), sort_keys=True, separators=(",", ":"))
    )
