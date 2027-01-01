"""Reconcile receipt, disconnect, SQLite restart and visible time against Woo writes."""

import json
import sys
from collections import Counter, defaultdict
from datetime import datetime
from hashlib import sha256
from itertools import pairwise

from . import catch_renew_droplease_live as live

OUT = live.ROOT / "results/measured/catch-renew-droplease.json"
PIN = "61283847949fa1f918fffb6a7a27043bf3b8663838983b203d18ef3a5f01c6eb"
MODES = live.MODES


def need(v):
    if not v:
        raise ValueError("conflicting receipt or timeline")


def frozen():
    raw = OUT.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return json.loads(raw)


def amount(row):
    total = row["price"] + row["fee"]
    return total if row["stock"] and total <= 110000 else None


def check_cart(row, q):
    live.woo.verify("quote", q)
    need(row["version"] == q["version"] and row["end"] <= q["begin"])
    need(q["amount"] == (row["price"] + row["fee"] if row["stock"] else None))


def audit(c, plan, index):
    need(all(c[k] == v for k, v in plan.items()))
    a, b = c["initial"], c["change"]
    q, f = c["quote"], c["fresh"]
    live.woo.verify("save", a, [*live.BASE, 0])
    live.woo.verify("save", b, [*live.SCENES[c["scene"]], 0])
    check_cart(a, q)
    check_cart(b, f)
    t = q["end"]
    need(a["version"] == 2 * index - 1 and b["version"] == 2 * index)
    need(c["until"] == t + c["span"] and c["closed"] == t + 1800)
    need(
        t
        <= c["cut"]
        <= c["requested"]
        <= b["begin"]
        <= b["end"]
        <= c["resume"]
        <= f["begin"]
        <= f["end"]
        <= c["stop"]
    )
    need(c["requested"] >= t + 130)
    need((b["begin"] < c["until"]) == c["breach"])
    if not c["breach"]:
        need(c["requested"] >= c["until"])
    w = c["worker"]
    seq = (
        ["registered", "received", "offline", "failed"]
        + (["loaded"] if c["restart"] else [])
        + ["failed", "received"]
    )
    need(
        [m["op"] for m in w] == seq and all(y["at"] >= x["at"] for x, y in pairwise(w))
    )
    need(
        w[0]["at"] <= q["begin"]
        and w[1]["at"] <= c["cut"] <= w[2]["at"] <= w[-2]["at"] <= c["resume"]
    )
    need(all(m["error"] == "ECONNREFUSED" for m in w if m["op"] == "failed"))
    need({m["pid"] for m in w[:4]} == {w[0]["pid"]})
    need({m["pid"] for m in w[4:]} == {w[-1]["pid"]})
    need((w[0]["pid"] != w[-1]["pid"]) == c["restart"])
    if c["restart"]:
        need(w[3]["at"] <= c["killed"] <= w[4]["at"] <= c["restored"] <= w[5]["at"])
    else:
        need(c["killed"] is c["restored"] is None)
    for m in w:
        if m["op"] in ("failed", "registered"):
            continue
        src, until = (f, c["closed"]) if m is w[-1] else (q, c["until"])
        stored = m["watch"]
        offer = stored["offer"]
        need(
            not stored["hold"]
            and stored["cap"] == 110000
            and stored["version"] == src["version"]
        )
        need(stored["enrolled"] == w[0]["watch"]["enrolled"] < t)
        need(
            offer
            == {k: src[k] for k in ("version", "end", "amount", "status")}
            | {"scope": "OW-D/1/guest/KRW", "until": until, "closed": c["closed"]}
        )
        dt = m["html"].split('datetime="')[1].split('"')[0]
        need(round(datetime.fromisoformat(dt).timestamp() * 1000) == until)
        show = (
            src["amount"] is not None
            and src["amount"] <= 110000
            and stored["seen"] < until - 50
        )
        need(
            m["answer"]
            == (
                {
                    "status": "show",
                    "version": src["version"],
                    "until": until - 50,
                    "amount": src["amount"],
                }
                if show
                else {"status": "hidden"}
            )
        )
    for row, source, delivery in zip(c["requests"], (q, f), (w[1], w[-1]), strict=True):
        need(
            row["bytes"] > 0
            and row["version"] == source["version"]
            and source["end"] <= row["at"] <= delivery["at"]
        )
    updates = c["updates"]
    kinds = ["first", "down"] + (["off", "back"] if c["restart"] else []) + ["fresh"]
    need([u["kind"] for u in updates] == kinds)
    need(
        w[1]["at"] <= updates[0]["at"] <= c["cut"]
        and w[2]["at"] <= updates[1]["at"] <= b["begin"]
    )
    need(w[-1]["at"] <= updates[-1]["at"] <= c["stop"])
    if c["restart"]:
        need(updates[2]["at"] == c["killed"] and updates[3]["at"] == c["restored"])
    for u in updates:
        if u["kind"] == "off":
            need(u["parsed"] is u["version"] is None)
        else:
            fresh = u["kind"] == "fresh"
            need(u["parsed"] == (c["closed"] if fresh else c["until"]))
            need(u["version"] == (f if fresh else q)["version"])
    rows = c["samples"]
    need(
        not c["errors"]
        and rows[0]["at"] < c["cut"] < c["resume"] < rows[-1]["at"] <= c["stop"]
    )
    need(all(x["at"] <= y["at"] for x, y in pairwise(rows)))
    seq = ["start", *kinds]
    events = [0, *[u["at"] for u in updates], c["stop"]]
    phases = []
    for s in rows:
        i = seq.index(s["phase"])
        phases.append(i)
        need(events[i] <= s["at"] <= events[i + 1])
        need(s["values"] == values(c, s))
    need(phases == sorted(phases) and 1 in phases and len(seq) - 1 in phases)


def values(c, s):
    m = s["phase"]
    if m in ("start", "off"):
        return [None] * len(MODES)
    if m == "fresh":
        return [amount(c["change"]) if s["at"] < c["closed"] else None] * len(MODES)
    if m == "first":
        return [105000] * len(MODES)
    elapsed = s["at"] - c["quote"]["end"]
    return [
        105000 if elapsed < duration else None
        for duration in (
            0,
            1800,
            250,
            600,
            1000,
            c["swap"],
            c["span"],
            c["span"] - 50,
            c["span"],
        )
    ]


def segments(c, limit=50):
    need(type(limit) is int and limit > 0)
    b = c["change"]
    for x, y in pairwise(c["samples"]):
        lo = max(x["at"], c["cut"])
        hi = min(y["at"], x["at"] + limit, c["resume"])
        if lo < min(hi, b["begin"]):
            yield x, min(hi, b["begin"]) - lo, 105000
        if max(lo, b["end"]) < hi:
            yield x, hi - max(lo, b["end"]), amount(b)


def score(rows, limit=50):
    out = defaultdict(Counter)
    for c in rows:
        for x, dt, target in segments(c, limit):
            for mode, v in zip(MODES, x["values"], strict=True):
                r = out[mode]
                r["sampled"] += dt
                if target is not None:
                    r["eligible"] += dt
                    if v == target:
                        r["correct"] += dt
                    elif v is None:
                        r["hidden"] += dt
                    else:
                        r["priceError"] += dt
                elif v is not None:
                    r["invalid"] += dt
                if v is not None and v != target:
                    r["wrong"] += dt
    return out


def best(rows):
    # The earliest erroneous sample's age is the largest safe common TTL.
    by_age = defaultdict(Counter)
    for c in rows:
        for x, dt, target in segments(c):
            if x["phase"] in ("start", "off"):
                continue
            age = -1 if x["phase"] == "first" else x["at"] - c["quote"]["end"]
            by_age[age]["correct" if target == 105000 else "wrong"] += dt
    ttl = min([1800] + [age for age, v in by_age.items() if v["wrong"]])
    need(ttl >= 0)
    return {
        "ttl": ttl,
        "correct": sum(v["correct"] for age, v in by_age.items() if age < ttl),
    }


def report(doc):
    need(doc["sources"] == live.sources() and len(doc["runs"]) == 2)
    cases = []
    for idx, r in enumerate(doc["runs"], 1):
        need(r["shop"] == idx and tuple(r["modes"]) == MODES)
        for j, (c, p) in enumerate(zip(r["cases"], live.design(idx), strict=True), 1):
            audit(c, p, j)
            cases.append(c)
    main = [c for c in cases if not c["breach"]]
    return {
        "normal": score(main),
        "bypass": score([c for c in cases if c["breach"]]),
        "best": best(main),
        "running": score([c for c in main if not c["restart"]]),
        "restart": score([c for c in main if c["restart"]]),
    }


if __name__ == "__main__":
    need(sys.argv[1:] == [])
    print(json.dumps(report(frozen())))
