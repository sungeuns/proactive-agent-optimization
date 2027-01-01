"""Project a changing catalog into anonymized window and page counts."""

import json
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from hashlib import sha256
from multiprocessing import get_context
from pathlib import Path

from . import catch_renew_firststock_history_source as previous

ROOT, data, need = previous.ROOT, previous.data, previous.need
PLAN = ROOT / "research/catch-renew-firstdesk-history-plan.ko.md"
GAPS, STATUS = previous.GAPS, previous.REASONS
STRIDES = (2, 4, 8)
WIDTHS = (10, 100)
RATES = (1, 10, 100)
COHORTS = (
    "all",
    "first",
    "permanent",
    "exactRoster",
    "continuousKey",
    "complete",
    "onlyMissing",
    "onlyUnclear",
    "bothGaps",
    "endpointsMatch",
)
COST = "ticks registered ready whole fullRows oldPages oldRows oldReady stable stableRows custom sameKey priorMissing"
CHURN = "start end union permanent seen ready missing unclear exits newcomers comeback matched adjacent same exactFirst reentryReady continuousReady lookedUp"
WORDS = "outOfRange starts finalMissing finalUnclear finalOff readyEnd"


def product_sort(k):
    return sha256(data.encode(k)).digest()


def ceildiv(a, b):
    return (a + b - 1) // b


def sources():
    return {
        **previous.sources(),
        "source": previous.sha(Path(__file__)),
        "deskPlan": previous.sha(PLAN),
    }


def costs():
    return {
        str(rate): {str(width): data.tally(COST) for width in WIDTHS} for rate in RATES
    }


def projected(tables):
    """Maintain immutable positions allocated on first appearance only."""
    by_id = {}
    flags = []
    listed = []
    values = []
    churn = data.tally(CHURN)
    last = set()
    permanent = set(tables[0])
    lookup = {}
    for i, table in enumerate(tables):
        for k in table:
            if k not in lookup:
                lookup[k] = product_sort(k)
        unseen = sorted(table.keys() - by_id.keys(), key=lookup.get)
        for k in unseen:
            by_id[k] = len(by_id)
            flags.append(int.from_bytes(lookup[k][-8:], "big") % 100)
            values.append([data.GAP] * i)
        current = {by_id[k] for k in table}
        if i:
            churn["newcomers"] += len(unseen)
            churn["exits"] += len(last - current)
            churn["comeback"] += len(current - last) - len(unseen)
            churn["matched"] += len(last & current)
            churn["adjacent"] += 1
            churn["same"] += last == current
        else:
            churn["start"] = len(current)
        churn["exactFirst"] += table.keys() == tables[0].keys()
        churn["seen"] += len(table)
        permanent.intersection_update(table)
        for k, pos in by_id.items():
            code = previous.code(*table[k]) if k in table else data.GAP
            churn["ready"] += code > 0
            churn["missing"] += code == data.GAP
            churn["unclear"] += code == 0
            if i and pos < len(by_id) - len(unseen) and code > 0:
                churn["lookedUp"] += 1
                if pos not in last:
                    churn["reentryReady"] += 1
                else:
                    churn["continuousReady"] += 1
            values[pos].append(code)
        ordered = [by_id[k] for k in sorted(table, key=lookup.get)]
        listed.append(ordered)
        last = current
    churn.update(union=len(by_id), permanent=len(permanent), end=len(last))
    return churn, values, flags, listed


def page_cost(ordered, flags, values):
    """Look up known watches. Last page, stable group, and direct ID list use the same keys."""
    result = costs()
    known = 0
    for j in range(1, len(ordered)):
        prev, current = ordered[j - 1 : j + 1]
        known = max(known, max(prev, default=-1) + 1)
        present = set(prev)
        for rate in RATES:
            selected = [i for i in range(known) if flags[i] < rate]
            if not selected:
                continue
            eligible = {i for i in selected if values[i][j] > 0}
            missing = len(eligible - present)
            for width in WIDTHS:
                rec = result[str(rate)][str(width)]
                old = {i // width for i, pos in enumerate(prev) if flags[pos] < rate}
                stable = {pos // width for pos in selected}
                # Each previous page number may be requested once even if now out of range.
                groups = [current[n * width : (n + 1) * width] for n in old]
                found = set().union(*groups) & eligible
                rec.update(
                    ticks=1,
                    registered=len(selected),
                    ready=len(eligible),
                    whole=max(1, ceildiv(len(current), width)),
                    fullRows=len(current),
                    oldPages=len(old),
                    oldRows=sum(map(len, groups)),
                    oldReady=len(found),
                    stable=len(stable),
                    stableRows=sum(min(known - n * width, width) for n in stable),
                    custom=ceildiv(len(selected), width),
                    sameKey=len(found & present),
                    priorMissing=missing,
                )
    return result


def new_stats():
    return {
        "cohorts": {k: [0] * 4 for k in COHORTS},
        "end": data.tally(WORDS),
        "cadence": {str(k): [[0] * 4 for _ in range(4)] for k in STRIDES},
        "reset": [[0] * 4 for _ in range(4)],
        "days": {},
    }


def classify(history, price):
    return int(max(history, default=0) > price) + 2 * int(data.OFF in history)


def compare(values, pages, days):
    stats = {str(gap): new_stats() for gap in GAPS}
    # Epoch increments whenever any catalog key appears or disappears.
    epochs = [0]
    for i in range(1, len(pages)):
        epochs.append(epochs[-1] + int(pages[i] != pages[i - 1]))
    for gap in GAPS:
        rec = stats[str(gap)]
        end = rec["end"]
        counts = rec["cohorts"]
        stride = list(rec["cadence"].values())
        for start in range(len(days) - gap):
            stop = start + gap
            same = epochs[start] == epochs[stop]
            equal = pages[start] == pages[stop]
            elapsed = str(days[stop] - days[start])
            eligible = 0
            for k in pages[start]:
                path = values[k]
                price = path[start]
                if price <= 0:
                    continue
                end["starts"] += 1
                final = path[stop]
                if final <= 0:
                    end[("finalUnclear", "finalOff", "finalMissing")[-final]] += 1
                    continue
                end["readyEnd"] += 1
                if final > price:
                    end["outOfRange"] += 1
                    continue
                eligible += 1
                inside = path[start + 1 : stop]
                truth = classify(inside, price)
                counts["all"][truth] += 1
                if path[0] != data.GAP:
                    counts["first"][truth] += 1
                if data.GAP not in path:
                    counts["permanent"][truth] += 1
                if same:
                    counts["exactRoster"][truth] += 1
                if equal:
                    counts["endpointsMatch"][truth] += 1
                missing = data.GAP in inside
                unclear = 0 in inside
                counts[
                    ("complete", "onlyMissing", "onlyUnclear", "bothGaps")[
                        int(missing) + 2 * int(unclear)
                    ]
                ][truth] += 1
                if not missing:
                    counts["continuousKey"][truth] += 1
                    reset = truth
                else:
                    last = len(inside) - inside[::-1].index(data.GAP)
                    reset = classify(inside[last:], price)
                rec["reset"][truth][reset] += 1
                for width, matrix in zip(STRIDES, stride, strict=True):
                    got = classify(inside[width - 1 :: width], price)
                    matrix[truth][got] += 1
            rec["days"][elapsed] = rec["days"].get(elapsed, 0) + eligible
    return stats


def analyze(tables, days):
    need(len(days) == len(tables) and days and days == sorted(set(days)))
    churn, values, flags, listed = projected(tables)
    return {
        "churn": churn,
        "pages": page_cost(listed, flags, values),
        "windows": compare(values, listed, days),
    }


def study(name, files, root):
    wool = name == "wool"
    stores = (1002, 1003) if wool else (0, 205)
    audits = {s: data.tally("rows badKey duplicates empty") for s in stores}
    days = [date.fromisoformat(row["day"]).toordinal() for row in files]
    panels = {s: [] for s in stores}
    n = 0
    for meta in files:
        part, rows = data.panel(root, meta, wool, stores, audits)
        n += rows
        for s in stores:
            panels[s].append(part[s])
    return {
        "lines": n,
        "stores": {
            str(s): {"input": audits[s], **analyze(panels.pop(s), days)} for s in stores
        },
    }


def capture(root):
    with ProcessPoolExecutor(max_workers=4, mp_context=get_context("spawn")) as pool:
        futures = {k: pool.submit(study, k, v, root) for k, v in data.files().items()}
        return {
            "sources": sources(),
            "markets": {k: r.result() for k, r in futures.items()},
        }


if __name__ == "__main__":
    print(json.dumps(capture(ROOT / "artifacts"), sort_keys=True, indent=2))
