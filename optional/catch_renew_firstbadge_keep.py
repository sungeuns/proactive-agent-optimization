"""Count how many public prices are needed to identify a live re-entry after an offline interval."""

import argparse
import json
import sys
from collections import Counter
from itertools import accumulate, pairwise
from pathlib import Path

from . import catch_renew_firstbadge_keep_source as src
from . import catch_renew_firstbadge_keep_strict as strict

ROOT = src.hk.ROOT
N = src.N
PLAN = ROOT / "research/catch-renew-firstbadge-keep-plan.ko.md"
OUT = ROOT / "results/catch-renew-firstbadge-keep.json"
PIN = "69397c008898182c8956506ce19d83cc6c75ad76be538c50f0c55794e3588ac2"
PINS = {
    PLAN: "23d6e7d7b43e3828f40d1f6e4504ed6b04b37de44168f984afc96f8b64cf3aef",
    Path(
        src.__file__
    ): "a9ad157ad3bdab1fe557e58d071ad13afaee3a9b1efd0198a8abe1d1c0837cab",
    Path(
        src.hk.__file__
    ): "4253479bd6c0d2fa9ce214fc0be007e9395375f56da1204acac7dbcd573a7c97",
}
PCTS = (90, 95, 100)
DEPTHS = (2, 3, 5, 10)
MODES = ("days", "changes", "peaks")
PAUSES = (1, 2, 7, 14, 30)
VARIABLE = (1, 2, 8, 1, 21, 4, 2, 15, 6)
SCHEDULES = {str(p): tuple((t - p, t) for t in range(p, N)) for p in PAUSES} | {
    "irregular": tuple(pairwise(accumulate(VARIABLE, initial=0)))
}
METRICS = (
    "unknown",
    "known",
    "entries",
    "ended",
    "direct",
    "repeat",
    "exact",
    "eligible",
    "stable",
    "cheaper_found",
    "cheaper_false",
    "old_peak_false",
    "old_peak_found",
)
need = src.hk.need


def sources():
    for p, want in PINS.items():
        need(src.hk.digest(p.read_bytes()) == want)
    return {str(p.relative_to(ROOT)): v for p, v in PINS.items()}


def index(prices, cap):
    """Information available at each observation. Reset on missing data."""
    entries = count = 0
    begin = 0
    recent = -1
    before = None
    stack = []
    out = []
    for i, p in enumerate(prices):
        if p is None:
            begin = i + 1
            before = None
            recent = -1
            count = 0
            stack = []
            out.append(None)
            continue
        if before is not None and before > cap >= p:
            entries += 1
        if p != before:
            count += 1
        while stack and stack[-1] <= p:
            stack.pop()
        stack.append(p)
        if p > cap:
            recent = i
            last_count = count
        # Recoverability is governed by the most recent over-cap price.
        if recent < 0:
            out.append((begin, entries, recent, 0, 0, 0))
        else:
            peaks = 1
            while stack[-peaks] <= cap:
                peaks += 1
            out.append(
                (begin, entries, recent, i - recent + 1, count - last_count + 1, peaks)
            )
        before = p
    return out


def count(prices, cap, windows, ledger):
    timeline = index(prices, cap)
    for name, pairs in windows.items():
        counters = ledger[name]
        for start, end in pairs:
            item = timeline[end]
            if item is None or item[0] > start:
                counters["unknown"] += 1
                continue
            counters["known"] += 1
            _, num, recent, days, changes, peaks = item
            attempts = num - timeline[start][1]
            counters["entries"] += attempts
            a, b = prices[start], prices[end]
            if b > cap:
                counters["ended"] += attempts
                continue
            if a > cap:
                counters["direct"] += 1
            elif recent > start:
                counters["repeat"] += 1
                counters["exact"] += a == b
                counters["cheaper_found"] += b < a
                counters["old_peak_found"] += peaks <= 5
                counters["days", days] += 1
                counters["changes", changes] += 1
                counters["peaks", peaks] += 1
            else:
                counters["stable"] += 1
                counters["cheaper_false"] += b < a
                counters["old_peak_false"] += 0 < peaks <= 5
                continue
            counters["eligible"] += 1
            counters["ended"] += attempts - 1


def empty():
    return {str(p): {name: Counter() for name in SCHEDULES} for p in PCTS}


def table(values):
    counts = empty()
    for median, series in values:
        need(
            len(series) == N
            and all(p is None or type(p) is int and p > 0 for p in series)
        )
        for pct in PCTS:
            count(series, median * pct // 100, SCHEDULES, counts[str(pct)])
    return counts


def threshold(hits, total):
    return next((d for d in DEPTHS if total and 100 * hits[str(d)] >= 99 * total), None)


def report(row):
    data = {k: row[k] for k in METRICS}
    data["keep"] = {}
    for k in MODES:
        bins = {str(n): row[k, n] for n in range(2, N + 1) if row[k, n]}
        hits = {str(d): sum(v for n, v in bins.items() if int(n) <= d) for d in DEPTHS}
        data["keep"][k] = {
            "required": bins,
            "hits": hits,
            "at99": threshold(hits, row["repeat"]),
        }
    return data


def block(board):
    return {
        p: {gap: report(r) for gap, r in group.items()} for p, group in board.items()
    }


def build(panels):
    total = empty()
    years = {}
    for expected, (meta, rows) in zip(src.YEARS, panels, strict=True):
        need(meta["year"] == expected and meta["registered"] == len(rows))
        local = table(rows)
        for pct, values in local.items():
            for gap, counts in values.items():
                total[pct][gap].update(counts)
        years[str(expected)] = {"meta": meta, "scores": block(local)}
    return {
        "sources": sources(),
        "raw": src.hk.PINS,
        "attribution": src.hk.SOURCE,
        "url": src.hk.SITE,
        "clock_days": list(VARIABLE),
        "years": years,
        "total": block(total),
    }


def verify_row(row, total):
    need(set(row) == set(METRICS) | {"keep"} and set(row["keep"]) == set(MODES))
    need(all(type(row[k]) is int and row[k] >= 0 for k in METRICS))
    need(row["unknown"] + row["known"] == total)
    need(row["entries"] == row["ended"] + row["eligible"])
    need(row["known"] >= row["eligible"] + row["stable"])
    need(row["eligible"] == row["direct"] + row["repeat"])
    need(row["cheaper_found"] + row["exact"] <= row["repeat"])
    need(max(row["cheaper_false"], row["old_peak_false"]) <= row["stable"])
    for part in row["keep"].values():
        bins = part["required"]
        need(set(part) == {"hits", "required", "at99"})
        need(
            all(
                2 <= int(k) <= N and str(int(k)) == k and type(v) is int and v > 0
                for k, v in bins.items()
            )
        )
        need(sum(bins.values()) == row["repeat"])
        hits = {str(d): sum(v for n, v in bins.items() if int(n) <= d) for d in DEPTHS}
        need(hits == part["hits"] and part["at99"] == threshold(hits, row["repeat"]))
    for d in map(str, DEPTHS):
        a, b, c = [row["keep"][k]["hits"][d] for k in MODES]
        need(a <= b <= c)
    need(row["old_peak_found"] == row["keep"]["peaks"]["hits"]["5"])


def validate(doc):
    need(doc["sources"] == sources() and doc["raw"] == src.hk.PINS)
    need(doc["attribution"] == src.hk.SOURCE and doc["url"] == src.hk.SITE)
    need(doc["clock_days"] == list(VARIABLE))
    need(set(doc["years"]) == set(map(str, src.YEARS)))
    counts = empty()
    for year, block_data in doc["years"].items():
        m = block_data["meta"]
        need(m["year"] == int(year) and m["registered"] > 0)
        need(m["usable_days"] + m["unknown_days"] == m["registered"] * N)
        need(
            1
            <= m["max_skyline"]
            <= m["max_changes_including_first"]
            <= m["max_span"]
            <= N
        )
        need(set(block_data["scores"]) == set(counts))
        for pct, group in block_data["scores"].items():
            need(set(group) == set(SCHEDULES))
            for clock, row in group.items():
                verify_row(row, m["registered"] * len(SCHEDULES[clock]))
                agg = counts[pct][clock]
                for name in METRICS:
                    agg[name] += row[name]
                for method, details in row["keep"].items():
                    for n, v in details["required"].items():
                        agg[method, int(n)] += v
    need(block(counts) == doc["total"])
    return doc


def frozen():
    raw = OUT.read_bytes()
    need(src.hk.digest(raw) == PIN)
    return validate(json.loads(raw))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--raw", type=Path, help="Directory containing the nine local source archives"
    )
    opts = parser.parse_args()
    data = frozen()
    base = sys.modules[__name__]
    badge = strict.frozen(data, base)
    if opts.raw:
        panels = [src.panel(opts.raw, y) for y in src.YEARS]
        need(build(panels) == data)
        need(json.loads(json.dumps(strict.build(panels, base))) == badge)
    print(
        json.dumps(
            {"proof": data["total"]["95"]["7"], "badge": badge["total"]["95"]["7"]},
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
