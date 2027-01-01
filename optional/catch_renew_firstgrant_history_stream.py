"""Causal grant comparisons against the same eventual 25 percent spending limit."""

import json
from collections import Counter
from pathlib import Path

from . import catch_renew_firstcover_history as prior
from . import catch_renew_firstgrant_history_match as match

source, need = match.records, match.need
PLAN = source.ROOT / "research/catch-renew-firstgrant-history-stream-plan.ko.md"
OUT = source.ROOT / "results/catch-renew-firstgrant-history-stream.json"
PACE = 125
FRESH = 2000
GROUPS = (1, 4, 16, 64)
BASE = source.FEE // 4


def learn(hist):
    """Largest award in the cheapest prefix that fits one fourth of earlier nominal amounts."""
    if not hist:
        return BASE
    budget = sum(price * n for price, n in hist.items()) // 4
    upper = 0
    for price in sorted(hist):
        if budget < price:
            break
        upper = price
        budget -= hist[price] * price
    return upper


def stream(order, size, ceiling=source.FEE):
    """Close regular windows even when the final one does not fill."""
    need(
        type(size) is int
        and size > 0
        and type(ceiling) is int
        and 0 <= ceiling <= source.FEE
    )
    spent = gross = 0
    used = set()
    pending = []

    def close():
        nonlocal spent
        for r, delay in sorted(pending, key=lambda item: item[0].cost):
            if delay >= FRESH:
                why = "late"
            elif r.cost > ceiling:
                why = "above"
            elif spent + r.cost > gross // 4:
                why = "funds"
            elif not used.isdisjoint(r.items):
                why = "stock"
            else:
                spent += r.cost
                need(spent <= gross // 4)
                used.update(r.items)
                why = "grant"
            yield r, why, delay
        pending.clear()

    for r in order:
        gross += r.cost
        pending.append((r, (size - 1 - len(pending)) * PACE))
        if len(pending) == size:
            yield from close()
    yield from close()


def assess(rows, limit, size, cap=source.FEE):
    decisions = list(stream(rows, size, cap))
    picked = [r for r, z, _ in decisions if z == "grant"]
    stats = match.audit(picked, set(rows), limit, 1)
    reasons = Counter(why for _, why, _ in decisions)
    need(len(decisions) == len(rows) == len({r for r, _, _ in decisions}))
    need(all(d < FRESH for _, z, d in decisions if z == "grant"))
    return stats | {
        "late": reasons["late"],
        "above": reasons["above"],
        "funds": reasons["funds"],
        "stock": reasons["stock"],
        "grantWaitMs": sum(d for _, z, d in decisions if z == "grant"),
    }


def compare(rows, hist):
    order = sorted(rows, key=lambda r: r.rank)
    budget = sum(r.cost for r in order) // 4
    ceiling = learn(hist)
    report = {f"block{n}": assess(order, budget, n) for n in GROUPS}
    report["learned"] = assess(order, budget, 1, ceiling)
    report["fixed"] = assess(order, budget, 1, BASE)
    first = not hist
    if first:
        need(report["learned"] == report["fixed"])
    hist.update(r.cost for r in order)
    return {
        "rows": len(rows),
        "budget": budget,
        "startup": int(first and bool(rows)),
        "decisions": report,
    }


def summarize(raw):
    reports = []
    reduced = []
    by_store = {}
    for market, site in raw["markets"].items():
        for store, item in site["stores"].items():
            history = Counter()
            current = []
            for day, events in enumerate(item["requests"]):
                key = f"{market}/{store}/{day}"
                rows = [match.request(key, p, w, c) for p, w, c, *_ in events if c]
                entry = compare(rows, history)
                reports.append(entry)
                current.append(entry)
                if day % (source.GAP + 2) == 0:
                    reduced.append(entry)
            by_store[f"{market}-{store}"] = prior.add(current)
    return {
        "sources": {
            "plan": source.sim.SHA(PLAN),
            "code": source.sim.SHA(Path(__file__)),
            "allocation": source.sim.SHA(Path(match.__file__)),
        },
        "all": prior.add(reports),
        "disjoint": prior.add(reduced),
        "stores": by_store,
    }


def check(raw, original):
    r = summarize(raw)
    need(r == json.loads(OUT.read_bytes()))
    for key, group in (
        ("all", original["allocation"]["percent"]["25"]),
        ("disjoint", original["disjoint"]["assignment"]),
    ):
        value = r[key]
        need(
            value["rows"] == group["input"]["requests"]
            and value["budget"] == group["input"]["budget"]
        )
        for v in value["decisions"].values():
            need(v["awards"] <= group["methods"]["optimal"]["awards"])
            need(v["face"] <= value["budget"])
            need(
                v["late"] + v["above"] + v["funds"] + v["stock"] + v["awards"]
                == value["rows"]
            )
    return r
