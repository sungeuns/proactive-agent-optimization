"""Charge full discovery scans, including the first one, at fixed cadences."""

import json
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from multiprocessing import get_context
from pathlib import Path

from . import catch_renew_firstdesk_history_source as source

ROOT, data, need = source.ROOT, source.data, source.need
PLAN = ROOT / "research/catch-renew-firstdesk-history-follow-plan.ko.md"
WIDTH = 100
GAP = 8
CADENCES = (1, 2, 4, 8, 16, 0)
METRICS = "fullReads directReads ready missedReady supported lost"
CONTROL = (
    "windows supports gap unsupportedReturn unsupportedOnly resetLoss noOffEvidence"
)


def pins():
    sha = source.previous.sha
    return {"plan": sha(PLAN), "source": sha(Path(__file__)), "base": source.sources()}


def control_row():
    return {k: data.tally(CONTROL) for k in ("empty", "nonempty")}


def classify(history, price):
    """Independent of the bitmask implementation in the original experiment."""
    return any(v > price for v in history) or data.OFF in history


def observed(values, pages):
    counts = control_row()
    eligible = [[] for _ in pages]
    for i, row in enumerate(pages[:-GAP]):
        j = i + GAP
        empty = any(not page for page in pages[i + 1 : j])
        c = counts["empty" if empty else "nonempty"]
        for pos in row:
            seq = values[pos]
            start = seq[i]
            if not (start > 0 and 0 < seq[j] <= start):
                continue
            mid = seq[i + 1 : j]
            supported = classify(mid, start)
            if supported:
                eligible[i].append(pos)
            c["windows"] += 1
            c["supports"] += supported
            if data.GAP in mid:
                c["gap"] += 1
                c["unsupportedReturn"] += data.OFF not in mid
                c["unsupportedOnly"] += not supported
                cursor = len(mid)
                while mid[cursor - 1] != data.GAP:
                    cursor -= 1
                c["resetLoss"] += supported and not classify(mid[cursor:], start)
                c["noOffEvidence"] += not supported and all(
                    v == data.GAP or v > 0 for v in mid
                )
    return counts, eligible


def replay(share, mask, ready, eligible, pages):
    desired = {index for index, d in enumerate(mask) if d < share}
    selected = [desired.intersection(page) for page in pages]
    wanted = [desired.intersection(rows) for rows in ready]
    truth = [desired.intersection(rows) for rows in eligible]
    missing = sum(len(wanted[i]) for i in range(1, len(pages)) if not pages[i - 1])
    # Only charge missed *known* items to empty-panel effects.
    seen = set()
    absent = 0
    for i, keys in enumerate(selected):
        if i and not pages[i - 1]:
            absent += len(wanted[i] & seen)
        seen.update(keys)
    need(absent <= missing)
    runs = {}
    for step in CADENCES:
        known = set()
        outcome = data.tally(METRICS)
        for now, board in enumerate(pages):
            if now == 0 or (step and now % step == 0):
                outcome["fullReads"] += max(1, source.ceildiv(len(board), WIDTH))
                known.update(selected[now])
            else:
                outcome["directReads"] += source.ceildiv(len(known), WIDTH)
            outcome["ready"] += len(wanted[now])
            outcome["missedReady"] += len(wanted[now] - known)
            outcome["supported"] += len(truth[now])
            outcome["lost"] += len(truth[now] - known)
        runs[str(step)] = outcome
    return {"afterEmpty": absent, "schedules": runs}


def analyze(tables):
    _, values, mask, pages = source.projected(tables)
    control, eligible = observed(values, pages)
    ready = [{pos for pos in row if values[pos][i] > 0} for i, row in enumerate(pages)]
    return {
        "control": control,
        "watch": {
            str(s): replay(s, mask, ready, eligible, pages) for s in source.RATES
        },
    }


def study(name, files, root):
    wool = name == "wool"
    stores = (1002, 1003) if wool else (0, 205)
    audits = {s: data.tally("rows badKey duplicates empty") for s in stores}
    days = [date.fromisoformat(row["day"]).toordinal() for row in files]
    need(days == sorted(set(days)))
    panels = {s: [] for s in stores}
    for meta in files:
        part, _ = data.panel(root, meta, wool, stores, audits)
        for s in stores:
            panels[s].append(part[s])
    return {str(s): analyze(panels.pop(s)) for s in stores}


def capture(root):
    with ProcessPoolExecutor(max_workers=4, mp_context=get_context("spawn")) as pool:
        tasks = {k: pool.submit(study, k, v, root) for k, v in data.files().items()}
        return {"sources": pins(), "markets": {k: r.result() for k, r in tasks.items()}}


if __name__ == "__main__":
    print(json.dumps(capture(ROOT / "artifacts"), indent=2, sort_keys=True))
