"""Validate launches using only preceding samples, including setup for this watch."""

import json
import sys
from collections import defaultdict
from hashlib import sha256
from statistics import median

from . import catch_renew_droplease_fence as fence
from . import catch_renew_droplease_timer_live as live
from .catch_renew_droplease import need

OUT = fence.OUT.with_name("catch-renew-droplease-timer.json")
PIN = "74c53b0310e0525225dcaf874f5214f6c41f3417de81107662592d24cf808de4"


def frozen():
    raw = OUT.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return json.loads(raw)


def check(row, expected, idx, history):
    _kind, term, mode = expected
    info = fence.check(row, expected, idx)
    reset = row["reset"]
    setup = row["initial"]["guard"]["entered"] - reset
    need(0 <= setup <= 60000)
    history.append(setup)
    lead = {
        "external": 0,
        "inside": term,
        "lead175": 175,
        "adaptive": max(75, min(300, int(median(history[-5:])))),
    }[mode]
    need(lead == row["lead"])
    w = row["write"]
    until = row["quote"]["grant"]
    need(w["call"] >= max(w["request"], until - lead))
    need(w["edit"]["begin"] >= until)
    info["outside"] = w["call"] - w["request"]
    info["active"] = w["returned"] - w["call"]
    info["margin"] = w["edit"]["begin"] - until
    need(info["outside"] + info["active"] == info["duration"])
    return info


def report(doc):
    need(doc["sources"] == live.sources() and len(doc["runs"]) == 2)
    cases = defaultdict(dict)
    for n, rows in enumerate(doc["runs"], 1):
        history = []
        for idx, (row, expected) in enumerate(
            zip(rows, live.design(n), strict=True), 1
        ):
            kind, term, mode = expected
            p = cases[n, kind, term]
            need(mode not in p)
            p[mode] = check(row, expected, idx, history)
    need(len(cases) == 24 and all(set(p) == set(live.MODES) for p in cases.values()))
    result = {}
    for m in live.MODES:
        allrows = [p[m] for p in cases.values()]
        summary = {
            k: sum(v[k] for v in allrows)
            for k in ("duration", "active", "outside", "wait", "early", "old", "ontime")
        }
        summary["median"] = {
            k: median(v[k] for v in allrows)
            for k in ("duration", "wait", "active", "margin")
        }
        summary["worst"] = max(v["duration"] for v in allrows)
        for ref in ["external", "inside"]:
            diffs = [p[ref]["duration"] - p[m]["duration"] for p in cases.values()]
            summary[ref] = {"saved": median(diffs), "faster": sum(v > 0 for v in diffs)}
        result[m] = summary
    return result


if __name__ == "__main__":
    need(sys.argv[1:] == [])
    print(json.dumps(report(frozen())))
