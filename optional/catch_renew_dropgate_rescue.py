"""Audit the second pair of stores and their delayed status checks."""

import json
import sys
from collections import defaultdict
from hashlib import sha256

from . import catch_renew_dropgate as base
from . import catch_renew_dropgate_rescue_live as follow
from .catch_renew_dropgate import need

OUT = base.OUT.with_name("catch-renew-dropgate-rescue.json")
PIN = "832e2b8437995d89eb2dbe12acfc59642950c0c41925e549bf5307ff2e28a565"
MODES = ("clean", "gap", "repair", "fast", "fixed", "hint", "silent", "backup")


def frozen():
    raw = OUT.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return json.loads(raw)


def schedule(r):
    series = defaultdict(list)
    periodic = defaultdict(list)
    omitted = set(r["omitted"])
    for h in sorted(r["heads"], key=lambda x: x["at"]):
        m, v, n = h["mode"], h["wanted"], h["attempt"]
        need(r["ready"] <= h["at"] <= h["read"] and h["at"] <= r["stop"])
        need(0 <= v <= h["version"] <= 96 and type(h["pending"]) is bool)
        if h["kind"] == "periodic":
            need(m in ("repair", "backup") and n is None)
            periodic[m].append(h)
            continue
        need(h["kind"] == "pending" and type(n) is int and 0 <= n <= 3)
        need(m in MODES[3:] and v > 0)
        need(m not in ("silent", "backup") or v not in omitted)
        path = series[m, v]
        need(n == len(path))
        if n == 0:
            wait = {"fast": 40, "fixed": 120}.get(m, r["states"][v]["lead"] + 25)
            due = r["events"][3 * v - 2]["at"] + wait
        else:
            last = path[-1]
            need(last["pending"] and last["version"] == v)
            due = last["read"] + (0, 20, 40, 80)[n]
        need(h["at"] >= due - 1)
        path.append(h)
    need(set(periodic) == {"repair", "backup"})
    for m in ("hint", "fast", "fixed"):
        for v in omitted:
            path = series[m, v]
            need(path and not path[-1]["pending"] and path[-1]["version"] == v)
    return series


def report(doc):
    need(doc["sources"] == follow.sources() and len(doc["runs"]) == 2)
    for n, r in enumerate(doc["runs"], 1):
        base.audit(r, n, MODES)
        schedule(r)
    return base.totals(doc)


if __name__ == "__main__":
    need(sys.argv[1:] == [])
    print(json.dumps(report(frozen())))
