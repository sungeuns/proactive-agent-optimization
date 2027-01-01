"""Generate counts of matching public marks. No branch, SKU, date, amount or code leaves the loader."""

import json
import multiprocessing
import sys
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from pathlib import Path

from . import catch_bridge_cost as bridge

ROOT = bridge.ROOT
OUT = ROOT / "results/measured/catch-ledger-history.json"
PLAN = ROOT / "research/catch-ledger-plan.ko.md"
DIGEST = bridge.retail.digest
PIN = "11958911eef5dca3b167dbe593ae7559f7115b0cf9368b5a6aa7cde4db960b77"


def need(value):
    if not value:
        raise ValueError("Inconsistent consecutive-board evidence")


def marks(left, right):
    a, (p, q), u = left
    b, (s, t), v = right
    return (a != b) * 16 + (s != p) * 8 + (t != q) * 4 + (v > u) * 2 + (v < u)


def compare(previous, current, counts, shapes):
    for branch in previous.keys() | current.keys():
        left, right = previous.get(branch, {}), current.get(branch, {})
        counts.update(
            pairs=1,
            prior=len(left),
            latest=len(right),
            priorOnly=len(left.keys() - right.keys()),
            latestOnly=len(right.keys() - left.keys()),
        )
        shape = Counter()
        for sku in left.keys() & right.keys():
            a, b = left[sku], right[sku]
            if len(a) != 1 or len(b) != 1:
                counts["multiple"] += 1
            else:
                shape[marks(a[0], b[0])] += 1
        if shape:
            counts.update(eligiblePairs=1, rows=sum(shape.values()))
            shapes[tuple(sorted(shape.items()))] += 1


def scan(arg):
    cohort, files = arg
    previous = prior_day = None
    data = defaultdict(Counter)
    arrays = defaultdict(Counter)
    coverage = Counter()
    for spec in files:
        stats, current, _ = bridge.observe(*spec)
        today = date.fromisoformat(spec[1])
        coverage.update(
            files=1,
            included=stats["included"],
            links=sum(len(lst) for g in current.values() for lst in g.values()),
        )
        if previous is not None:
            gap = (today - prior_day).days
            need(gap > 0)
            k = cohort + ("_day" if gap == 1 else "_gap")
            data[k]["edges"] += 1
            compare(previous, current, data[k], arrays[k])
        previous = current
        prior_day = today
    return coverage, data, arrays


def sources():
    need(DIGEST(bridge.OUT) == PIN)
    return {
        str(f.relative_to(ROOT)): DIGEST(f)
        for f in (PLAN, Path(__file__), Path(bridge.__file__), bridge.OUT)
    }


def measure():
    all_counts = defaultdict(Counter)
    shapes = defaultdict(Counter)
    total = Counter()
    datasets = bridge.source()
    with ProcessPoolExecutor(
        max_workers=3, mp_context=multiprocessing.get_context("spawn")
    ) as pool:
        for coverage, counts, hist in pool.map(scan, datasets.values()):
            total.update(coverage)
            for key in hist:
                all_counts[key].update(counts[key])
                shapes[key].update(hist[key])
    return {
        "sources": sources(),
        "coverage": total,
        "cells": {
            k: {
                "flow": all_counts[k],
                "hist": [
                    [count, list(map(list, shape))]
                    for shape, count in sorted(rows.items())
                ],
            }
            for k, rows in shapes.items()
        },
    }


def num(n):
    return type(n) is int and 0 < n < 10**8


def verify(obj):
    need(set(obj) == {"coverage", "cells", "sources"} and obj["sources"] == sources())
    coverage = obj["coverage"]
    need(
        coverage["files"] == 102
        and coverage["links"] == 2194494
        and 0 < coverage["included"] <= coverage["links"]
    )
    need(set(obj["cells"]) == {"base_day", "base_gap", "repeat_day", "repeat_gap"})
    for group, edges in (("base", 70), ("repeat", 24)):
        need(
            sum(
                cell["flow"]["edges"]
                for k, cell in obj["cells"].items()
                if k.startswith(group)
            )
            == edges
        )
    for cell in obj["cells"].values():
        f = cell["flow"]
        need(
            set(f)
            == {
                "pairs",
                "prior",
                "latest",
                "priorOnly",
                "latestOnly",
                "multiple",
                "eligiblePairs",
                "rows",
                "edges",
            }
        )
        need(all(num(v) for v in f.values()))
        need(f["pairs"] >= f["eligiblePairs"])
        need(
            f["prior"] - f["priorOnly"]
            == f["latest"] - f["latestOnly"]
            == f["multiple"] + f["rows"]
        )
        batches = rows = 0
        prior = []
        for n, shape in cell["hist"]:
            need(num(n) and prior < shape)
            prior = shape
            last = -1
            for k, v in shape:
                need(type(k) is int and last < k <= 30 and k % 4 != 3 and num(v))
                last = k
                rows += v * n
            batches += n
        need(batches == f["eligiblePairs"] and rows == f["rows"])
    return obj


def main():
    need(sys.argv[1:] in ([], ["--measure"], ["--replay"]))
    if sys.argv[1:]:
        calc = verify(measure())
        if sys.argv[1] == "--measure":
            with OUT.open("x") as sink:
                print(
                    json.dumps(calc, sort_keys=True, separators=(",", ":")), file=sink
                )
        else:
            need(calc == json.loads(OUT.read_bytes()))
    obj = verify(json.loads(OUT.read_bytes()))
    for k, cell in obj["cells"].items():
        print(k, cell["flow"])


if __name__ == "__main__":
    main()
