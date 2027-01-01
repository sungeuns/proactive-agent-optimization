"""Classify only what independent product extrema can prove, then replay ambiguous histories."""

import json
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from multiprocessing import get_context
from pathlib import Path

from . import catch_renew_firstbasket_history_source as sim

ROOT, need, data = sim.ROOT, sim.need, sim.data
PLAN = ROOT / "research/catch-renew-firstbasket-history-bounds-plan.ko.md"
COHORTS = ("clear", "partial", "empty")
FATES = ("unavailable", "bounded", "allOver", "oneOver", "replay")
CHECKS = ("single", "singleChecked", "itemMax", "certified")
MEASURES = "starts eligible over proofError unavailable bounded allOver oneOver replay replayHigh maxBelowFree"


def pins():
    return {
        "source": sim.SHA(Path(__file__)),
        "plan": sim.SHA(PLAN),
        "base": sim.pins(),
    }


def cost_range(lo, hi):
    floor = sim.shipping(lo, sim.LIMIT)
    ceiling = sim.shipping(hi, sim.LIMIT)
    if lo < sim.LIMIT <= hi:
        floor = min(floor, sim.LIMIT)
        ceiling = max(ceiling, sim.LIMIT - 1 + sim.FEE)
    return floor, ceiling


def summary(lines):
    result = []
    for item in zip(*lines, strict=True):
        available = [price for price in item if price > 0]
        result.append(
            (
                min(available, default=0),
                max(available, default=0),
                len(available),
                data.OFF in item,
            )
        )
    return result


def bound(items, n, budget):
    if any(not row[2] for row in items):
        return "unavailable", False
    low = sum(row[0] for row in items)
    high = sum(row[1] for row in items)
    small, large = cost_range(low, high)
    if large <= budget:
        return "bounded", False
    missing = sum(n - row[2] for row in items)
    if small > budget and missing < n:
        return "allOver", True
    for a, b, count, _ in items:
        if missing != n - count:
            continue
        # The other products were available when this one reached either extremum.
        if (
            cost_range(low, high - b + a)[0] > budget
            or cost_range(low + b - a, high)[0] > budget
        ):
            return "oneOver", True
    return "replay", None


def box():
    return {"counts": data.tally(MEASURES), "matrix": {m: sim.blank() for m in CHECKS}}


def evaluate(record, series):
    sums = sim.full(series)
    budget = sim.shipping(sums[0], sim.LIMIT)
    eligible = sums[-1] > 0 and sim.shipping(sums[-1], sim.LIMIT) <= budget
    truth = sim.direct(sums, sim.LIMIT)
    solo = sim.single(series)
    cnt = record["counts"]
    cnt["starts"] += 1
    mx = record["matrix"]
    mx["single"][truth][solo] += 1
    mx["singleChecked"][truth][solo if eligible else 0] += 1
    naive = proven = 0
    if eligible:
        cnt["eligible"] += 1
        cnt["over"] += truth & 1
        inside = series[1:-1]
        items = summary(inside)
        out = any(r[3] for r in items)
        peak = sum(r[1] for r in items)
        predicted = all(r[2] for r in items) and sim.shipping(peak, sim.LIMIT) > budget
        naive = sim.reason(predicted, out)
        fate, high = bound(items, len(inside), budget)
        cnt[fate] += 1
        if high is None:
            high = False
            for row in inside:
                if min(row) > 0 and sim.shipping(sum(row), sim.LIMIT) > budget:
                    high = True
            cnt["replayHigh"] += high
        proven = sim.reason(high, out)
        cnt["proofError"] += truth != proven
        need(proven == truth)
        if not predicted and truth & 1:
            need(peak >= sim.LIMIT and sim.shipping(peak, sim.LIMIT) <= budget)
            cnt["maxBelowFree"] += 1
    mx["itemMax"][truth][naive] += 1
    mx["certified"][truth][proven] += 1


def analyze(tables):
    rows = sim.project(tables)
    panels = {str(w): {k: box() for k in COHORTS} for w in sim.WIDTHS}
    for j in range(len(tables) - sim.GAP):
        empty = not all(tables[j + 1 : j + 1 + sim.GAP])
        enrolled = [r[j : j + 1 + sim.GAP] for r in rows if r[j] > 0]
        for w in sim.WIDTHS:
            for pos in range(0, len(enrolled) - w + 1, w):
                group = enrolled[pos : pos + w]
                tag = (
                    "empty"
                    if empty
                    else "partial"
                    if any(0 in row or data.GAP in row for row in group)
                    else "clear"
                )
                evaluate(panels[str(w)][tag], list(zip(*group, strict=True)))
    return panels


def study(name, files, root):
    wool = name == "wool"
    stores = (1002, 1003) if wool else (0, 205)
    panels = {s: [] for s in stores}
    audits = {s: data.tally("rows badKey duplicates empty") for s in stores}
    days = [date.fromisoformat(r["day"]).toordinal() for r in files]
    need(days == sorted(set(days)))
    rows = 0
    for meta in files:
        parts, count = data.panel(root, meta, wool, stores, audits)
        rows += count
        for s in stores:
            panels[s].append(parts[s])
    return {
        "lines": rows,
        "files": len(days),
        "stores": {str(s): analyze(panels.pop(s)) for s in stores},
    }


def capture(root):
    with ProcessPoolExecutor(max_workers=4, mp_context=get_context("spawn")) as pool:
        tasks = {k: pool.submit(study, k, v, root) for k, v in data.files().items()}
        return {"sources": pins(), "markets": {k: v.result() for k, v in tasks.items()}}


if __name__ == "__main__":
    print(json.dumps(capture(ROOT / "artifacts"), sort_keys=True, indent=2))
