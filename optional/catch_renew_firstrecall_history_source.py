"""Rebuild the FirstCover candidates. Retain only counts of subsequent state paths."""

import json
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from multiprocessing import get_context
from pathlib import Path

from . import catch_renew_firstcover_history_source as prior

ROOT, sim, need, data = prior.ROOT, prior.sim, prior.need, prior.data
GAP, FOLLOW = prior.GAP, 7
PLAN = ROOT / "research/catch-renew-firstrecall-history-plan.ko.md"
STATES = "VSBOU"  # valid, above shown only, over budget, off, unknown
WIDTHS = sim.WIDTHS


def pins():
    return {
        "plan": sim.SHA(PLAN),
        "code": sim.SHA(Path(__file__)),
        "prior": prior.pins(),
    }


def due(v):
    if not v or v == data.OFF:
        return v
    need(v > 0)
    return sim.shipping(v, prior.FREE)


def follow(group, t, offer, n, pulses):
    prev = tuple(line[t] for line in group)
    value = offer.quote
    active = True
    path = ""
    for step in range(n):
        j = t + step + 1
        lines = tuple(line[j] for line in group)
        goods = prior.later(group, j)
        current = due(goods)
        state = STATES[prior.status(offer, goods)]
        ok = 0 < current <= offer.quote
        need(ok == (state == "V") and (current == value or lines != prev))
        count = pulses[step]
        count[0] += sum(x != y for x, y in zip(prev, lines, strict=True))
        count[1] += lines != prev
        count[2] += current != value
        count[3] += ok != active
        count[4] += current > offer.quote and goods < offer.goods
        prev, value, active = lines, current, ok
        path += state
    return path


def cohort(series, w, day, n):
    pulses = [[0] * 5 for _ in range(n)]
    reasons = [0] * 4
    patterns = Counter()
    for i in range(0, len(series) - w + 1, w):
        group = series[i : i + w]
        initial = sim.full(
            zip(*(line[day : day + GAP + 1] for line in group), strict=True)
        )
        reason, offer = prior.candidate(initial)
        reasons[reason] += 1
        if offer is not None:
            path = follow(group, day + GAP, offer, n, pulses)
            patterns[path] += 1
    return {
        "reasons": reasons,
        "signals": pulses,
        "patterns": dict(sorted(patterns.items())),
    }


def analyze(tables):
    histories = sim.project(tables)
    days = []
    for j in range(len(tables) - GAP):
        eligible = [row for row in histories if row[j] > 0]
        n = min(FOLLOW, len(tables) - 1 - j - GAP)
        days.append({str(w): cohort(eligible, w, j, n) for w in WIDTHS})
    return days


def study(name, files, root):
    wool = name == "wool"
    stores = (1002, 1003) if wool else (0, 205)
    panels = {s: [] for s in stores}
    audits = {s: data.tally("rows badKey duplicates empty") for s in stores}
    days = [date.fromisoformat(row["day"]).toordinal() for row in files]
    need(days == sorted(set(days)))
    lines = 0
    for meta in files:
        parts, n = data.panel(root, meta, wool, stores, audits)
        lines += n
        for s in stores:
            panels[s].append(parts[s])
    return {
        "lines": lines,
        "files": len(days),
        "days": days,
        "stores": {str(s): analyze(panels.pop(s)) for s in stores},
    }


def capture(root):
    with ProcessPoolExecutor(max_workers=4, mp_context=get_context("spawn")) as pool:
        jobs = {k: pool.submit(study, k, v, root) for k, v in data.files().items()}
        return {"sources": pins(), "markets": {k: v.result() for k, v in jobs.items()}}


if __name__ == "__main__":
    print(
        json.dumps(capture(ROOT / "artifacts"), sort_keys=True, separators=(",", ":"))
    )
