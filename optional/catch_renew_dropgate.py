"""Resolve measured card exposure against stable WooCommerce price intervals."""

import json
import sys
from collections import Counter, defaultdict
from hashlib import sha256
from itertools import pairwise

from . import catch_renew_dropgate_capture as live

OUT = live.ROOT / "results/measured/catch-renew-dropgate.json"
PIN = "9d9ba1f7d884885ab3d6e0439547145a49d277b44e75179248fd31490a680a32"
MODES = (
    "price",
    "stock",
    "fast",
    "after",
    "early",
    "pause",
    "lag",
    "loss",
    "gap",
    "repair",
)
LIMIT = 50


def need(ok):
    if not ok:
        raise ValueError("Conflicting display observation")


def frozen():
    raw = OUT.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return json.loads(raw)


def available(row, cap):
    total = row["price"] + row["fee"]
    return total if row["stock"] and total <= cap else None


def intervals(r, limit=LIMIT):
    """Piecewise constant visual readings, clipped at measurement and write boundaries."""
    need(type(limit) is int and limit > 0)
    fs = r["states"]
    seq = r["samples"]
    p = 0
    for i, row in enumerate(fs[1:], 1):
        start = row["end"]
        end = fs[i + 1]["begin"] if i + 1 < len(fs) else r["stop"]
        while p + 1 < len(seq) and seq[p + 1]["at"] <= start:
            p += 1
        k = p
        while k < len(seq) and seq[k]["at"] < end:
            t = seq[k]["at"]
            left = max(t, start)
            right = min(
                end, t + limit, seq[k + 1]["at"] if k + 1 < len(seq) else r["stop"]
            )
            if left < right:
                yield row, left, right, seq[k]["values"]
            k += 1


def audit(r, n, modes=MODES):
    fs = r["states"]
    need(r["shop"] == n and r["cap"] == live.CAP and tuple(r["modes"]) == modes)
    need(len(fs) == 97 and not r["errors"] and r["op"] == "final")
    need(fs[0]["version"] == 0 and fs[0]["end"] <= r["ready"])
    need(tuple(fs[0][f] for f in ("price", "stock", "fee")) == live.HIGH)
    live.woo.verify("read", fs[0])
    need(len(r["events"]) == len(r["sent"]) == 288)
    for i, (plan, state) in enumerate(zip(live.design(n), fs[1:], strict=True), 1):
        need(all(plan[k] == state[k] for k in plan))
        live.woo.verify(
            "save", state, [plan[k] for k in ("price", "stock", "fee", "lead")]
        )
        need(
            state["version"] == i
            and fs[i - 1]["end"]
            <= state["start"]
            <= state["pending"]
            <= state["notice"]
            <= state["returned"]
        )
        need(state["end"] <= state["returned"])
        need(
            (fs[i + 1]["start"] if i < 96 else r["stop"])
            >= state["returned"] + state["hold"] - 1
        )
        for j, (op, t) in enumerate(
            zip(
                ("start", "pending", "save"),
                ("start", "notice", "returned"),
                strict=True,
            )
        ):
            k = (i - 1) * 3 + j
            sent = r["sent"][k]
            got = r["events"][k]
            need(
                sent["op"] == got["op"] == op and sent["version"] == got["version"] == i
            )
            need(state[t] <= sent["at"] <= got["at"] <= r["stop"] and sent["bytes"] > 0)
            if j and "lag" in modes:
                need(got["deferred"] >= got["at"] + 74)
    need(r["omitted"] == [x["version"] for x in fs[1:] if x["omit"]])
    requests = r["requests"]
    need(
        Counter(t["url"] for t in requests)
        == Counter({"/live": 1, "/current": len(r["heads"]), "/cart": len(r["checks"])})
    )
    need(
        Counter(t["id"] for t in requests if t["url"] == "/cart")
        == Counter(c["id"] for c in r["checks"])
    )
    need(
        Counter(
            (t["version"], t["pending"]) for t in requests if t["url"] == "/current"
        )
        == Counter((h["version"], h["pending"]) for h in r["heads"])
    )
    quotes = {}
    for i, q in enumerate(r["quotes"], 1):
        need(
            q["id"] == i
            and q["asked"] <= q["start"] <= q["begin"] <= q["end"] <= q["returned"]
        )
        live.woo.verify("quote", q)
        if q["version"] is not None:
            v = q["version"]
            state = fs[v]
            need(
                q["amount"]
                == (state["price"] + state["fee"] if state["stock"] else None)
            )
            need(
                state["begin"] <= q["end"]
                and (v == len(fs) - 1 or q["begin"] <= fs[v + 1]["end"])
            )
        quotes[i] = q
    need(set(quotes) == {c["id"] for c in r["checks"]})
    for c in r["checks"]:
        q = quotes[c["id"]]
        need(c["mode"] in modes and c["reason"] in ("head", "timer", "commit"))
        need(
            c["reason"] != "head"
            or c["mode"] in {h.get("mode", "repair") for h in r["heads"]}
        )
        need(r["ready"] <= c["at"] <= c["done"] and q["returned"] <= c["done"])
        need(c["result"] in ("superseded", "uncertain", "empty", "high", "show"))
        if c["result"] == "show":
            need(
                q["version"] is not None
                and q["version"] >= c["version"]
                and q["amount"] is not None
                and q["amount"] <= live.CAP
                and c["done"] - q["end"] < 1000
            )
        if c["result"] == "empty":
            need(q["amount"] is None)
        if c["result"] == "high":
            need(q["amount"] > live.CAP)
    valid = {available(s, r["cap"]) for s in fs}
    need(
        len(r["samples"]) > 100
        and r["ready"] <= r["samples"][0]["at"] <= r["samples"][-1]["at"] <= r["stop"]
    )
    need(all(b["at"] >= a["at"] for a, b in pairwise(r["samples"])))
    for row in r["samples"]:
        need(len(row["values"]) == len(modes) and set(row["values"]) <= valid)


def classify(v, target):
    if v is None:
        return "quiet" if target is None else "hidden"
    if target is None:
        return "invalid"
    return "correct" if target == v else "priceError"


def metrics(r, limit=LIMIT, by=None):
    counts = defaultdict(Counter)
    for row, left, right, values in intervals(r, limit):
        target = available(row, r["cap"])
        for mode, v in zip(r["modes"], values, strict=True):
            k = (mode, row[by]) if by else mode
            counter = counts[k]
            counter[classify(v, target)] += right - left
            counter["sampled"] += right - left
            if target is not None:
                counter["eligible"] += right - left
            if v is not None and v != target:
                counter["wrong"] += right - left
    if by is None:
        for c in r["checks"]:
            counts[c["mode"]]["requests"] += 1
        for head in r["heads"]:
            counts[head.get("mode", "repair")]["heads"] += 1
    return counts


def totals(doc, limit=LIMIT, by=None):
    result = defaultdict(Counter)
    for r in doc["runs"]:
        for k, row in metrics(r, limit, by).items():
            result[k].update(row)
    return result


def report(doc):
    need(doc["sources"] == live.sources() and len(doc["runs"]) == 2)
    for n, r in enumerate(doc["runs"], 1):
        audit(r, n)
    return totals(doc)


if __name__ == "__main__":
    need(sys.argv[1:] == [])
    print(json.dumps(report(frozen())))
