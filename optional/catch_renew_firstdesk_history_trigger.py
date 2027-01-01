"""Simulate an external discovery signal separately from direct watch enrollment."""

import json
from pathlib import Path

from . import catch_renew_firstdesk_history_follow as follow

source = follow.source
ROOT = source.ROOT
PLAN = ROOT / "research/catch-renew-firstdesk-history-trigger-plan.ko.md"
MODES = ("registered", "signal", "lagged", "signal16", "lagged16")
COUNTS = "signalReads directReads fullReads triggered missedReady lost"


def pins():
    sha = source.previous.sha
    return {"plan": sha(PLAN), "source": sha(Path(__file__)), "base": follow.pins()}


def replay(rate, flags, ready, eligible, pages):
    target = {pos for pos, f in enumerate(flags) if f < rate}
    desired = [target.intersection(row) for row in ready]
    starts = [target.intersection(row) for row in eligible]
    result = {}
    for mode in MODES:
        registered = mode == "registered"
        lag = mode.startswith("lagged")
        periodic = mode.endswith("16")
        known = set()
        pending = False
        counts = source.data.tally(COUNTS)
        for i, row in enumerate(pages):
            scan = False
            if registered:
                known.update(desired[i])
            elif i == 0 or periodic and i % 16 == 0:
                scan = True
                pending = False
            else:
                counts["signalReads"] += 1
                fresh = bool(desired[i] - known)
                scan = pending if lag else fresh
                counts["triggered"] += scan
                pending = fresh and not scan
            if scan:
                known.update(target.intersection(row))
                counts["fullReads"] += max(1, source.ceildiv(len(row), follow.WIDTH))
            else:
                counts["directReads"] += source.ceildiv(len(known), follow.WIDTH)
            counts["missedReady"] += len(desired[i] - known)
            counts["lost"] += len(starts[i] - known)
        result[mode] = counts
    return result


def analyze(tables):
    _, values, mask, pages = source.projected(tables)
    _, starts = follow.observed(values, pages)
    ready = [{pos for pos in row if values[pos][i] > 0} for i, row in enumerate(pages)]
    return {str(s): replay(s, mask, ready, starts, pages) for s in source.RATES}


def study(name, files, root):
    wool = name == "wool"
    stores = (1002, 1003) if wool else (0, 205)
    audits = {s: source.data.tally("rows badKey duplicates empty") for s in stores}
    panels = {s: [] for s in stores}
    for meta in files:
        part, _ = source.data.panel(root, meta, wool, stores, audits)
        for s in stores:
            panels[s].append(part[s])
    return {str(s): analyze(panels.pop(s)) for s in stores}


def capture(root):
    with source.ProcessPoolExecutor(
        max_workers=4, mp_context=source.get_context("spawn")
    ) as pool:
        tasks = {
            k: pool.submit(study, k, v, root) for k, v in source.data.files().items()
        }
        return {"sources": pins(), "markets": {k: r.result() for k, r in tasks.items()}}


if __name__ == "__main__":
    print(json.dumps(capture(ROOT / "artifacts"), indent=2, sort_keys=True))
