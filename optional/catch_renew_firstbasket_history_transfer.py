"""Charge actual gzip downloads for common boards, independent joins, and optional fallback."""

import gzip
import json
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from pathlib import Path

from . import catch_renew_firstbasket_history_mask as mask

sim, ROOT, need, data = mask.sim, mask.ROOT, mask.need, mask.data
PLAN = ROOT / "research/catch-renew-firstbasket-history-transfer-plan.ko.md"
COMMON = "runs products initial current full changes symbols online"
CASES = ("one", "all")
COUNTS = "watches fallback affected privateExtra privateStart privateAll privateChanges publicExtra supported"


def pins():
    return {
        "source": sim.SHA(Path(__file__)),
        "plan": sim.SHA(PLAN),
        "base": mask.pins(),
    }


def cost(value):
    return len(gzip.compress(data.encode(value), compresslevel=6, mtime=0))


def edits(prev, later):
    out = []
    i = -1
    for p, (a, b) in enumerate(zip(prev, later, strict=True)):
        if a != b:
            out.extend((p - i, b))
            i = p
    return out


def restore(prev, diff):
    result = prev.copy()
    i = -1
    for p in range(0, len(diff), 2):
        i += diff[p]
        result[i] = diff[p + 1]
    return result


def symbols(row):
    values = row[1:-1]
    prices = [p for p in values if p > 0]
    lo = min(prices, default=0)
    hi = max(prices, default=0)
    bits = int(data.OFF in values)
    for p in values:
        bits = bits * 4 + (0 if p <= 0 else 1 if p == lo else 2 if p == hi else 3)
    return [lo, hi, bits]


def read(encoded):
    lo, hi, bits = encoded
    marks = [(bits >> (j * 2)) & 3 for j in range(6, -1, -1)]
    return (lo, hi, 7 - marks.count(0), bool(bits >> 14)), marks


def requires(rows, codes):
    sums = [sum(rows[0]), sum(rows[-1])]
    budget = sim.shipping(sums[0], sim.LIMIT)
    if min(rows[-1]) <= 0 or sim.shipping(sums[-1], sim.LIMIT) > budget:
        return False
    items, marks = zip(*(read(q) for q in codes), strict=True)
    _, out = mask.prior.bound(items, 7, budget)
    if out is None:
        out = mask.assess(items, zip(*marks, strict=True), budget, "edges")
    return out is None


def study_window(rows, ids, common, totals):
    whole = [list(v) for v in zip(*rows, strict=True)]
    prefix = cost([ids, whole[0]])
    final = edits(whole[0], whole[-1])
    need(restore(whole[0], final) == whole[-1])
    changes = [edits(whole[j], whole[j + 1]) for j in range(8)]
    prev = whole[0]
    for p, v in enumerate(changes, 1):
        prev = restore(prev, v)
        need(prev == whole[p])
    encoded = [symbols(row) for row in rows]
    old = cost(changes[:-1])
    common.update(
        runs=1,
        products=len(rows),
        initial=prefix,
        current=cost(final),
        full=cost(whole[1:-1]),
        changes=old,
        symbols=cost(encoded),
        online=sum(map(cost, changes)),
    )
    for w in sim.WIDTHS:
        affected = []
        n = len(rows) // w
        if not n:
            continue
        for i in range(0, n * w, w):
            if requires([s[i : i + w] for s in whole], encoded[i : i + w]):
                affected.append(i)
        for key in CASES:
            cnt = totals[str(w)][key]
            hits = affected if key == "all" else [0] if 0 in affected else []
            count = n if key == "all" else 1
            start = [v[: count * w] for v in whole]
            private = (
                prefix
                if n * w == len(rows) and count == n
                else cost([ids[: count * w], start[0]])
            )
            pub = old if hits else 0
            selected = [row[i : i + w] for i in hits for row in whole[1:-1]]
            extra = cost(selected) if hits else 0
            body = cost(start[1:])
            diff = cost([edits(start[j], start[j + 1]) for j in range(8)])
            cnt.update(
                watches=count,
                fallback=len(hits),
                affected=int(bool(hits)),
                privateExtra=extra,
                privateStart=private,
                privateAll=body,
                privateChanges=diff,
                publicExtra=pub,
                supported=1,
            )


def analyze(tables):
    common = data.tally(COMMON)
    totals = {str(w): {k: data.tally(COUNTS) for k in CASES} for w in sim.WIDTHS}
    keys = sorted(
        set().union(*(t.keys() for t in tables)), key=sim.relay.source.product_sort
    )
    ids = [sim.relay.source.product_sort(k)[-8:].hex() for k in keys]
    need(len(ids) == len(set(ids)))
    price = sim.project(tables)
    need(len(ids) == len(price))
    for j in range(len(tables) - 8):
        chosen = [i for i, p in enumerate(price) if p[j] > 0]
        if not chosen:
            continue
        rows = [
            [v if v != data.GAP else 0 for v in price[i][j : j + 9]] for i in chosen
        ]
        study_window(rows, [ids[i] for i in chosen], common, totals)
    return {"common": common, "cases": totals}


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
