"""Additional matched control using observed description changes, with marginal equality."""

import json
import multiprocessing
import sys
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from pathlib import Path

from . import catch_ledger_history as h
from . import catch_ledger_panel as p

need = h.need
PLAN = h.ROOT / "research/catch-ledger-words-plan.ko.md"
OUT = h.ROOT / "results/measured/catch-ledger-words.json"


def code(a, b):
    ((left, u),) = a.items()
    ((right, v),) = b.items()
    return (u.description != v.description) * 32 + h.marks(
        (left, (u.start, u.end), u.price), (right, (v.start, v.end), v.price)
    )


def panel(job):
    cohort, files = job
    prev = prior = None
    result = defaultdict(Counter)
    for spec in files:
        now = p.observe(*spec)
        day = date.fromisoformat(spec[1])
        if prev is not None:
            cell = cohort + ("_day" if (day - prior).days == 1 else "_gap")
            for k in prev.keys() & now.keys():
                a, b = prev[k], now[k]
                seq = Counter(
                    code(a[i], b[i])
                    for i in a.keys() & b.keys()
                    if len(a[i]) == len(b[i]) == 1
                )
                if seq:
                    result[cell][tuple(sorted(seq.items()))] += 1
        prev, prior = now, day
    return result


def measure():
    combined = defaultdict(Counter)
    with ProcessPoolExecutor(
        max_workers=3, mp_context=multiprocessing.get_context("spawn")
    ) as pool:
        for counts in pool.map(panel, h.bridge.source().values()):
            for k, v in counts.items():
                combined[k].update(v)
    return {
        k: [[n, list(map(list, seq))] for seq, n in sorted(c.items())]
        for k, c in combined.items()
    }


def sources():
    return {
        str(f.relative_to(h.ROOT)): h.DIGEST(f)
        for f in (Path(__file__), PLAN, Path(p.__file__), h.OUT)
    }


def marginal(data):
    result = Counter()
    previous = []
    for n, seq in data:
        need(h.num(n) and seq > previous)
        previous = seq
        base = Counter()
        last = -1
        for k, count in seq:
            need(type(k) is int and last < k <= 62 and h.num(count))
            last = k
            base[k % 32] += count
        result[tuple(sorted(base.items()))] += n
    return [[n, list(map(list, seq))] for seq, n in sorted(result.items())]


def verify(data):
    ref = h.verify(json.loads(h.OUT.read_bytes()))
    need(
        set(data) == {"sources", "cells"}
        and data["sources"] == sources()
        and data["cells"].keys() == ref["cells"].keys()
    )
    for k, seq in data["cells"].items():
        need(marginal(seq) == ref["cells"][k]["hist"])
    return data


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--measure"], ["--replay"]))
    if sys.argv[1:]:
        cells = measure()
        calc = verify({"cells": cells, "sources": sources()})
        if sys.argv[1] == "--measure":
            with OUT.open("x") as sink:
                print(
                    json.dumps(calc, sort_keys=True, separators=(",", ":")), file=sink
                )
        else:
            need(calc == json.loads(OUT.read_bytes()))
    verify(json.loads(OUT.read_bytes()))
    print("Verified each cohort against price, window and code counts")
