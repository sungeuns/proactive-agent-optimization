"""After scalar bounds, evaluate per-item timing symbols without exact intermediate prices."""

import json
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from pathlib import Path

from . import catch_renew_firstbasket_history_bounds as prior

sim, ROOT, need, data = prior.sim, prior.ROOT, prior.need, prior.data
PLAN = ROOT / "research/catch-renew-firstbasket-history-mask-plan.ko.md"
MODES = ("availability", "peak", "edges")


def pins():
    return {
        "plan": sim.SHA(PLAN),
        "source": sim.SHA(Path(__file__)),
        "prior": prior.pins(),
    }


def symbols(lines, items):
    return [
        [
            0 if v <= 0 else 1 if v == a else 2 if v == b else 3
            for v, (a, b, _, _) in zip(row, items, strict=True)
        ]
        for row in lines
    ]


def assess(items, bits, budget, mode):
    ambiguous = False
    for row in bits:
        if 0 in row:
            continue
        lo = hi = 0
        for (a, b, _, _), tag in zip(items, row, strict=True):
            if a == b or mode == "edges" and tag == 1:
                hi += a
                lo += a
            elif mode != "availability" and tag == 2:
                hi += b
                lo += b
            else:
                lo += a + (mode == "edges")
                hi += b - (mode != "availability")
        small, large = prior.cost_range(lo, hi)
        if small > budget:
            return True
        if large > budget:
            ambiguous = True
    return None if ambiguous else False


def evaluate(book, rows):
    sums = sim.full(rows)
    budget = sim.shipping(sums[0], sim.LIMIT)
    if sums[-1] <= 0 or sim.shipping(sums[-1], sim.LIMIT) > budget:
        return
    book["eligible"] += 1
    middle = rows[1:-1]
    items = prior.summary(middle)
    _, decision = prior.bound(items, len(middle), budget)
    target = bool(sim.direct(sums, sim.LIMIT) & 1)
    if decision is not None:
        need(decision == target)
        return
    book["tested"] += 1
    book["high"] += target
    marks = symbols(middle, items)
    need(all(len(v) == len(items) for v in marks))
    for mode in MODES:
        result = assess(items, marks, budget, mode)
        if result is None:
            book[mode + "Replay"] += 1
            book[mode + "High"] += target
        else:
            need(result == target)


def fresh():
    return dict.fromkeys(
        [
            "eligible",
            "tested",
            "high",
            *(m + k for m in MODES for k in ("Replay", "High")),
        ],
        0,
    )


def analyze(tables):
    series = sim.project(tables)
    result = {str(w): fresh() for w in sim.WIDTHS}
    for j in range(len(tables) - sim.GAP):
        selected = [row[j : j + sim.GAP + 1] for row in series if row[j] > 0]
        for w in sim.WIDTHS:
            for i in range(0, len(selected) - w + 1, w):
                evaluate(result[str(w)], list(zip(*selected[i : i + w], strict=True)))
    return result


def study(name, files, root):
    wool = name == "wool"
    stores = (1002, 1003) if wool else (0, 205)
    panels = {s: [] for s in stores}
    audits = {s: data.tally("rows badKey duplicates empty") for s in stores}
    for meta in files:
        parts, _ = data.panel(root, meta, wool, stores, audits)
        for s in stores:
            panels[s].append(parts[s])
    return {str(s): analyze(panels.pop(s)) for s in stores}


def capture(root):
    with ProcessPoolExecutor(max_workers=4, mp_context=get_context("spawn")) as pool:
        tasks = {k: pool.submit(study, k, v, root) for k, v in data.files().items()}
        return {"sources": pins(), "markets": {k: v.result() for k, v in tasks.items()}}


if __name__ == "__main__":
    print(json.dumps(capture(ROOT / "artifacts"), sort_keys=True, indent=2))
