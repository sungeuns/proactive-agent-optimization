"""Verify ordering, event contents and incremental bytes of seller repetitions."""

import json
import sys
from collections import Counter
from hashlib import sha256

from . import catch_renew_dropgate as base
from . import catch_renew_dropgate_repeat_live as live
from .catch_renew_dropgate import need

OUT = base.OUT.with_name("catch-renew-dropgate-repeat.json")
PIN = "529cbc2e7baaac2e7bcb7e03b1e5e319f541c8898cfa6a115b3589eaa141be50"


def frozen():
    raw = OUT.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return json.loads(raw)


def size(v):
    body = "data: " + json.dumps(v, ensure_ascii=False, separators=(",", ":")) + "\n\n"
    return len(body.encode("utf8"))


def channel(r):
    cost = Counter()
    need(len(r["copies"]) == len(r["echoes"]) == 288)
    need(
        Counter((c["op"], c["pending"], c["version"]) for c in r["copies"])
        == Counter(
            (op, pending, i)
            for i in range(1, 97)
            for op, pending in (("repeat", True), ("repeat", False), ("ping", False))
        )
    )
    for c, e in zip(r["copies"], r["echoes"], strict=True):
        small = {k: c[k] for k in ("op", "version", "pending")}
        need(all(e[k] == v for k, v in small.items()))
        v = c["version"]
        row = r["states"][v]
        wait = 100 if c["op"] == "ping" else 5 if c["pending"] else 25
        original = r["sent"][3 * v - (2 if c["pending"] else 1)]
        need(original["at"] + wait - 1 <= c["at"] <= e["at"] <= r["stop"])
        full = small | {"lost": row["omit"]}
        if wait == 25:
            full.update(html=row["html"], stock=row["stock"])
        need(size(full) == c["bytes"] and size(small) == c["compact"])
        cost[c["op"]] += c["bytes"]
        cost[c["op"] + "Compact"] += c["compact"]
    for h in r["heads"]:
        need(r["ready"] <= h["at"] <= h["read"] and h["at"] <= r["stop"])
        need(
            (h["mode"] in ("poll", "fallback") and h["kind"] == "periodic")
            or (h["mode"] in ("stamp", "late", "long") and h["kind"] == "stamp")
        )
    return cost


def report(doc):
    need(doc["sources"] == live.sources() and len(doc["runs"]) == 2)
    cost = Counter()
    for i, r in enumerate(doc["runs"], 1):
        base.audit(r, i, live.MODES)
        cost.update(channel(r))
    return {"bytes": cost, "metrics": base.totals(doc)}


if __name__ == "__main__":
    need(sys.argv[1:] == [])
    print(json.dumps(report(frozen())))
