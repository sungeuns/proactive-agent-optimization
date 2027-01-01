"""Check Woo cart receipts, mutation waits and matched request latencies."""

import json
import sys
from collections import defaultdict
from hashlib import sha256
from statistics import median

from . import catch_renew_droplease_fence_live as live
from .catch_renew_droplease import check_cart, need

OUT = live.ROOT / "results/measured/catch-renew-droplease-fence.json"
PIN = "9823a9ee5694203ee27444e2651415727beefdf8e999ba8bd4545d2b50699208"


def frozen():
    raw = OUT.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return json.loads(raw)


def check(row, expected, idx):
    kind, term, mode = expected
    need((row["kind"], row["term"], row["mode"]) == expected)
    initial = row["initial"]
    q, probe, cart = row["quote"], row["probe"], row["cart"]
    w = row["write"]
    edit = w["edit"]
    guard = edit["guard"]
    due = q["end"] + term
    live.woo.verify("save", initial, [*live.lab.BASE, 0])
    live.woo.verify("save", edit, [*live.lab.EDITS[kind], 0])
    need(initial["version"] == 2 * idx - 1 and edit["version"] == 2 * idx)
    check_cart(initial, q)
    check_cart(edit, cart)
    need(q["grant"] == (None if mode == "direct" else due))
    need(probe["grant"] is cart["grant"] is None)
    need(guard["until"] == (q["grant"] or 0))
    need(
        q["end"]
        <= w["request"]
        <= w["call"]
        <= guard["entered"]
        <= guard["left"]
        <= edit["begin"]
        <= edit["end"]
        <= w["returned"]
        <= cart["begin"]
    )
    if mode != "direct":
        need(guard["left"] >= due)
    if mode == "external":
        need(w["call"] >= due)
    need(probe["begin"] >= due - 50)
    live.woo.verify("quote", probe)
    v = probe["version"]
    need(v in (None, q["version"], cart["version"]))
    if v is not None:
        source = q if v == q["version"] else cart
        need(probe["amount"] == source["amount"])
    ontime = probe["end"] < due
    if mode != "direct" and ontime:
        need(v == q["version"])
    return {
        "duration": w["returned"] - w["request"],
        "begin": edit["begin"] - w["request"],
        "wait": guard["left"] - guard["entered"],
        "early": edit["begin"] < due,
        "ontime": ontime,
        "old": ontime and v == q["version"],
        "new": ontime and v == cart["version"],
    }


def report(doc):
    need(doc["sources"] == live.sources() and len(doc["runs"]) == 2)
    pairs = defaultdict(dict)
    for n, rows in enumerate(doc["runs"], 1):
        for i, (row, expected) in enumerate(zip(rows, live.design(n), strict=True), 1):
            kind, term, mode = expected
            p = pairs[n, kind, term]
            need(mode not in p)
            p[mode] = check(row, expected, i)
    result = {}
    for length in live.LENGTHS:
        subset = [p for (_, _, t), p in pairs.items() if length == t]
        need(len(subset) == 6 and all(set(p) == set(live.MODES) for p in subset))
        stats = {}
        for mode in live.MODES:
            group = [p[mode] for p in subset]
            stats[mode] = {
                k: median(v[k] for v in group) for k in ("duration", "begin", "wait")
            }
            stats[mode].update(
                {k: sum(v[k] for v in group) for k in ("early", "ontime", "old", "new")}
            )
        diff = [p["external"]["duration"] - p["inside"]["duration"] for p in subset]
        stats["saved"] = median(diff)
        stats["range"] = [min(diff), max(diff)]
        stats["faster"] = sum(d > 0 for d in diff)
        result[length] = stats
    return result


if __name__ == "__main__":
    need(sys.argv[1:] == [])
    print(json.dumps(report(frozen())))
