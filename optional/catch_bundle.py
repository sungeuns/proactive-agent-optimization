"""Compare single and shared publishing schedules with same-width catalogue rows."""

import argparse
import random
from bisect import bisect_left
from collections import Counter
from functools import cache
from pathlib import Path
from unittest.mock import patch

from tools.lantern_latch_pulse_gap_window_overlap_run import publish

from . import catch_march as march
from . import catch_spacing as trial
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

FILE = ROOT / "results/measured/catch-bundle.json"
PLAN = "b2a6b5ad7365156ec5ec9a20f713a0bfb18f29a4b7ce19dd3e7096dfd8222260"
PIN = "3b4ef8a021309b84db3980e4734a4bbe55793388dfacd924ee2852fdb163ff29"
h = trial.h
GROUPS = (1, 10, 100, 1000)
MONTHS = {march.MONTH: (31, march.ARCHIVE), "2024-09": h.MONTHS["2024-09"]}
DAY = trial.DAY


def sources():
    need(digest((ROOT / "research/catch-bundle-plan.ko.md").read_bytes()) == PLAN)
    code = Path(__file__).read_bytes()
    marker = f'PIN = "{PIN}"'.encode()
    need(code.count(marker) == 1)
    return {
        "plan": PLAN,
        "parent": march.PIN,
        "replay": digest(code.replace(marker, b'PIN = ""')),
    }


@cache
def sizes(n):
    items = {f"S{i:06}": 100000 for i in range(n)}
    tables = []
    widths = []
    for i in range(4):
        tables.append([1700000000 + i, items])
        widths.append(len(publish("run", "Shop", tables)))
    return widths


def weight(n, packets):
    widths = sizes(n)
    return sum(widths[: min(3, packets)]) + max(0, packets - 3) * widths[-1]


def clocks(changes):
    order = sorted(changes)
    fixed = sorted(set(range(0, DAY, 300)).union(order))
    two = []
    for t, end in zip(order, [*order[1:], DAY], strict=True):
        two.append(t)
        for u in trial.seller.checks(t, changes[t], "two"):
            if u >= end:
                break
            two.append(u)
    return fixed, two


def group(out, windows):
    changes = {0: False}
    episodes = []
    for w in windows:
        if w is None:
            continue
        for i, t in enumerate(w.times[1:], 1):
            changes[t] = changes.get(t, False) or w.prices[i] < w.prices[i - 1]
        if min(w.prices) * 100 <= w.prices[0] * 99:
            episodes.extend(h.spot.intervals(w, 1)[1])
    out["groups"] += 1
    out["entries"] += len(episodes)
    for k, clock in zip(("fixed", "two"), clocks(changes), strict=True):
        out[k] += len(clock)
        out[k + "_bytes"] += weight(len(windows), len(clock))
        for start, end in episodes:
            i = bisect_left(clock, start)
            first = bisect_left(clock, start + 900)
            if first == len(clock) or clock[first] >= min(end, start + 3600):
                continue
            if first - i + 1 < 4:
                out[k + "_four"] += 1
            if first - i + 1 < 8:
                out[k + "_eight"] += 1


def panel(month):
    with patch.dict(h.spot.MONTHS, MONTHS):
        meta, days = h.spot.read(month)
    scores = {
        n: Counter(fixed_four=0, fixed_eight=0, two_four=0, two_eight=0) for n in GROUPS
    }
    for index, active in enumerate(days):
        watches = active + [None] * (meta["enrolled_products"] - len(active))
        random.Random(month + "-" + str(index)).shuffle(watches)
        for n in GROUPS:
            for i in range(0, len(watches), n):
                group(scores[n], watches[i : i + n])
    return {str(k): dict(v) for k, v in scores.items()}


def run():
    return {"sources": sources(), "months": {m: panel(m) for m in MONTHS}}


def check(doc):
    exact(doc["sources"], sources())
    for month in MONTHS:
        ref = (
            march.read()["rows"]
            if month == march.MONTH
            else trial.read()["months"][month]
        )["1"]
        rows = doc["months"][month]
        for method, key in (("fixed", "300"), ("two", "two")):
            exact(rows["1"][method], ref[key]["publications"])
            for n in GROUPS:
                row = rows[str(n)]
                exact(row["entries"], ref[key]["entries"])
                need(
                    0
                    <= row[method + "_four"]
                    <= row[method + "_eight"]
                    <= row["entries"]
                )
                need(row[method + "_bytes"] > row[method] > 0)
    return doc


def read():
    raw = FILE.read_bytes()
    need(digest(raw) == PIN)
    doc = h.decode(raw)
    need(canonical(doc) == raw)
    return check(doc)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--replay", action="store_true")
    args = cli.parse_args()
    doc = read()
    if args.replay:
        exact(run(), doc)
    for month, rows in doc["months"].items():
        for n, row in rows.items():
            print(
                month,
                n,
                row["fixed"],
                row["two"],
                round(row["fixed_bytes"] / row["two_bytes"], 2),
                row["two_four"],
                row["two_eight"],
                row["fixed_eight"],
            )
