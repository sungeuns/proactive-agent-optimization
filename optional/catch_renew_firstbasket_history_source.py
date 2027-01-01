"""Fixed multi-product interests. Retain counts only, with price and delivery assumptions explicit."""

import json
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from multiprocessing import get_context
from pathlib import Path

from . import catch_renew_firstrelay_history_source as relay

ROOT, data, need = relay.ROOT, relay.data, relay.need
PLAN = ROOT / "research/catch-renew-firstbasket-history-plan.ko.md"
SHA = relay.source.previous.sha
FEE, LIMIT, GAP = 700, 5000, 8
WIDTHS = (2, 4, 8, 10)
STEPS = (LIMIT, 2500, 0)
METHODS = (
    "single",
    "singleChecked",
    "separateOrders",
    "fixedFee",
    "fixedChecked",
    "ends",
    "anyGap",
    "stride2",
    "stride4",
    "changed",
)
COUNTERS = "starts offFinal unknownFinal overFinal readyFinal emptyInside crossedFree loseFree cheaperButOver dearerButWithin cheaperInsideOver soloFinalOver soloFinalMissing"
UNSURE = ("none", "individual", "empty")


def pins():
    return {
        "plan": SHA(PLAN),
        "compute": SHA(Path(__file__)),
        "reader": relay.source.previous.sources(),
        "order": SHA(Path(relay.source.__file__)),
    }


def shipping(value, limit):
    return value + (0 if limit and value >= limit else FEE)


def reason(over, off):
    return int(over) + 2 * int(off)


def blank():
    return [[0] * 4 for _ in range(4)]


def box():
    return {
        "counts": data.tally(COUNTERS),
        "truth": [0] * 4,
        "unknown": {g: [0] * 4 for g in UNSURE},
        "otherThresholds": {str(step): blank() for step in STEPS[1:]},
        "matrix": {m: blank() for m in METHODS},
    }


def full(series):
    """Pure statuses. A known unavailable item is sufficient even when another is unknown."""
    return [sum(q) if min(q) > 0 else data.OFF if data.OFF in q else 0 for q in series]


def changed(series):
    """Read an initial basket, then fold atomic per-edition changes into the running totals."""
    running = sum(series[0])
    last = list(series[0])
    off = lost = 0
    totals = [running]
    changes = 0
    for row in series[1:]:
        for i, v in enumerate(row):
            prior = last[i]
            if prior == v:
                continue
            changes += 1
            running += max(v, 0) - max(prior, 0)
            off += (v == data.OFF) - (prior == data.OFF)
            lost += (v <= 0) - (prior <= 0)
            last[i] = v
        totals.append(data.OFF if off else 0 if lost else running)
    return totals, changes


def direct(totals, limit):
    budget = shipping(totals[0], limit)
    if totals[-1] <= 0 or shipping(totals[-1], limit) > budget:
        return 0
    inner = totals[1:-1]
    return reason(
        any(q > 0 and shipping(q, limit) > budget for q in inner), data.OFF in inner
    )


def folded(totals):
    budget = shipping(totals[0], LIMIT)
    result = 0
    for v in totals[1:-1]:
        if v == data.OFF:
            result |= 2
        elif v > 0 and shipping(v, LIMIT) > budget:
            result |= 1
    if totals[-1] > 0 and shipping(totals[-1], LIMIT) <= budget:
        return result
    return 0


def single(series):
    out = 0
    for line in zip(*series, strict=True):
        if 0 < line[-1] <= line[0]:
            inside = line[1:-1]
            out |= reason(max(inside) > line[0], data.OFF in inside)
    return out


def split(series, totals):
    budget = shipping(totals[0], LIMIT)
    if totals[-1] <= 0 or sum(shipping(q, LIMIT) for q in series[-1]) > budget:
        return 0
    inside = totals[1:-1]
    return reason(
        any(
            v > 0 and sum(shipping(q, LIMIT) for q in row) > budget
            for v, row in zip(inside, series[1:-1], strict=True)
        ),
        data.OFF in inside,
    )


def measure(book, series, empty):
    sums = full(series)
    incremental, changes = changed(series)
    need(sums == incremental)
    a, b = sums[0], sums[-1]
    start = shipping(a, LIMIT)
    end = shipping(b, LIMIT) if b > 0 else 0
    inside = series[1:-1]
    uncertainty = any(data.GAP in row or 0 in row for row in inside)
    state = "empty" if empty else "individual" if uncertainty else "none"
    true = direct(sums, LIMIT)
    actual = folded(incremental)
    need(true == actual)
    totals = book["counts"]
    totals["starts"] += 1
    totals["emptyInside"] += empty
    ready = 0 < end <= start
    totals[
        "offFinal"
        if b == data.OFF
        else "unknownFinal"
        if b == 0
        else "overFinal"
        if end > start
        else "readyFinal"
    ] += 1
    totals["crossedFree"] += b > 0 and a < LIMIT <= b
    totals["loseFree"] += 0 < b < LIMIT <= a
    totals["cheaperButOver"] += 0 < b < a and end > start
    totals["dearerButWithin"] += a < b and ready
    totals["cheaperInsideOver"] += ready and any(
        0 < v < a and shipping(v, LIMIT) > start for v in sums[1:-1]
    )
    solo = single(series)
    totals["soloFinalOver"] += bool(solo and end > start)
    totals["soloFinalMissing"] += bool(solo and not b > 0)
    fixed = direct(sums, 0)
    book["truth"][true] += 1
    book["unknown"][state][true] += 1
    book["otherThresholds"]["2500"][true][direct(sums, 2500)] += 1
    book["otherThresholds"]["0"][true][fixed] += 1
    methods = book["matrix"]
    methods["single"][true][solo] += 1
    methods["singleChecked"][true][solo if ready else 0] += 1
    methods["separateOrders"][true][split(series, sums)] += 1
    methods["fixedFee"][true][fixed] += 1
    methods["fixedChecked"][true][fixed if ready else 0] += 1
    methods["ends"][true][direct([a, b], LIMIT)] += 1
    methods["anyGap"][true][true | 2 if ready and uncertainty else true] += 1
    methods["stride2"][true][direct(sums[::2], LIMIT)] += 1
    methods["stride4"][true][direct(sums[::4], LIMIT)] += 1
    methods["changed"][true][actual] += 1
    return changes


def project(tables):
    # The roster beyond each enrollment date is used only in retrospective evaluation.
    histories = {}
    for j, table in enumerate(tables):
        for item, row in table.items():
            if item not in histories:
                histories[item] = [data.GAP] * len(tables)
            histories[item][j] = relay.source.previous.code(*row)
    ordered = sorted(histories, key=relay.source.product_sort)
    return [histories[item] for item in ordered]


def analyze(tables):
    series = project(tables)
    totals = {m: box() for m in WIDTHS}
    starts = []
    changed_rows = dict.fromkeys(WIDTHS, 0)
    for j in range(len(tables) - GAP):
        empty = not all(tables[j + 1 : j + GAP])
        eligible = [row[j : j + GAP + 1] for row in series if row[j] > 0]
        starts.append([len(eligible), int(empty)])
        for width in WIDTHS:
            for n in range(0, len(eligible) - width + 1, width):
                lines = list(zip(*eligible[n : n + width], strict=True))
                changed_rows[width] += measure(totals[width], lines, empty)
    return {
        "roster": len(series),
        "rows": sum(map(len, tables)),
        "starts": starts,
        "sizes": {str(m): totals[m] | {"changedRows": changed_rows[m]} for m in WIDTHS},
    }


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
        "span": [days[j + GAP] - days[j] for j in range(len(days) - GAP)],
        "stores": {str(s): analyze(panels.pop(s)) for s in stores},
    }


def capture(root):
    with ProcessPoolExecutor(max_workers=4, mp_context=get_context("spawn")) as pool:
        tasks = {k: pool.submit(study, k, v, root) for k, v in data.files().items()}
        return {"sources": pins(), "markets": {k: v.result() for k, v in tasks.items()}}


if __name__ == "__main__":
    print(json.dumps(capture(ROOT / "artifacts"), sort_keys=True, indent=2))
