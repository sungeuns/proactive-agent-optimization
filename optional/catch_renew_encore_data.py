"""Sparse, repeated threshold-crossing replay on public PriceCatcher observations."""

import argparse
import json
from array import array
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

from .catch_renew_crossing_cost import CACHE, ROOT, cents, digest

PLAN = ROOT / "research/catch-renew-encore-data-plan.ko.md"
COST = ROOT / "research/catch-renew-encore-data-cost-plan.ko.md"
COST_HASH = "51c37aed6cd367d89c079bf070fe30c89acf8fd3b7fd762c32e9156d76503c20"
RESULT = ROOT / "results/measured/catch-renew-encore-data.json"
PLAN_HASH = "bfa7298279c10c1922287eab200c24704893c2bd90df87ba2683af995f41ee4e"
RESULT_HASH = "0b9c0721197a176d5cad92ae4d6cf600b201cc2754f9d64b1c907ff1519737ef"
RULES = (
    "always",
    "last",
    "max",
    "dated",
    "one",
    "two",
    "four",
    "eight",
    "suffix",
    "table",
)
CAPS = (1, 2, 4, 8)


def need(ok):
    if not ok:
        raise ValueError("invalid encore replay")


def read(cache, month):
    start = date(2024, month, 1)
    days = (date(2024, month + 3, 1) - start).days
    dates = {(start + timedelta(days=i)).isoformat().encode(): i for i in range(days)}
    panel, memo, bad, sources = {}, {}, set(), []
    for m in range(month, month + 3):
        path = cache / f"pricecatcher_2024-{m:02d}.csv"
        key = f"{m:02d}".encode()
        rows = duplicates = conflicts = empty = 0
        with path.open("rb") as stream:
            need(next(stream).strip() == b"date,premise_code,item_code,price")
            for line in stream:
                day, store, sku, price = line.rstrip().split(b",")
                need(day[5:7] == key and store.isdigit() and sku.isdigit())
                d = dates[day]
                rows += 1
                if price not in memo:
                    memo[price] = cents(price)
                v = memo[price]
                pair = (int(store), int(sku))
                if pair not in panel:
                    panel[pair] = array("i", [-1]) * days
                prev = panel[pair][d]
                if prev == v:
                    duplicates += 1
                elif prev >= 0:
                    conflicts += 1
                    bad.add(pair)
                panel[pair][d] = v
                if not v:
                    empty += 1
        sources.append(
            {
                "file": path.name,
                "sha256": digest(path),
                "rows": rows,
                "duplicates": duplicates,
                "conflicts": conflicts,
                "zero": empty,
            }
        )
    for pair in bad:
        del panel[pair]
    return panel, {
        "sources": sources,
        "days": days,
        "pairs": len(panel),
        "excluded": len(bad),
    }


def claims(points, prev, level, stack):
    """points excludes today. stack is the seller's increasing-day suffix maxima."""
    day, amount = points[prev]
    direct = amount > level
    old, peak = stack[0]
    rank = next(
        (k for k, (d, p) in enumerate(reversed(stack), 1) if d > day and p > level), 0
    )
    table = any(v > level for _, v in points[prev:])
    votes = (
        True,
        direct,
        peak > level,
        direct or (old > day and peak > level),
        *(direct or 0 < rank <= cap for cap in CAPS),
        direct or rank > 0,
        table,
    )
    need(votes[-1] == votes[-2])
    return votes


def empty():
    return {
        "first": 0,
        "later": 0,
        "seen_pairs": 0,
        "extra_pairs": 0,
        "reads": 0,
        "rows": 0,
        "cost": Counter(),
        "kept": Counter(),
        "all": Counter(),
        "complete": Counter(),
    }


def record(out, votes, new):
    out["new" if new else "same"] += 1
    for key, yes in zip(RULES, votes, strict=True):
        if yes:
            out[key if new else key + "_repeat"] += 1
            need(new or key in ("always", "max"))


def spend(points, prev, i, level, stack, changes, out):
    """Compare incremental delivery with a public, date-independent two-row cap."""
    day, amount = points[prev]
    low = points[i][1] <= level
    direct = amount > level
    delta = points[prev + 1 : i]
    changed = [
        points[k][1] for k in range(prev + 1, i) if points[k][1] != points[k - 1][1]
    ]
    peak = max((v for _, v in delta), default=0)
    price_change = direct or max(changed, default=0) > level
    short = direct or any(d > day and v > level for d, v in stack[-2:])
    refill = low and not short and len(stack) > 2 and stack[-2][0] > day
    full = short or (refill and any(d > day and v > level for d, v in stack))
    if low:
        need(full == price_change == (direct or peak > level))
    out["delta"] += len(delta)
    out["changed"] += len(changed)
    out["peak"] += bool(delta)
    out["public_changes"] += changes
    out["requests"] += refill
    out["two_plus"] += min(len(stack), 2) + refill * len(stack)


def replay(points, rate, step, out):
    """Count every observed return from over budget, even if polling misses it."""
    first, amount = points[0]
    limit = amount * rate // 100
    if min(v for _, v in points) > limit or max(v for _, v in points) <= limit:
        return
    prev = episode = shown = changes = 0
    gain = seen = False
    stack = []
    high = False
    for i, (day, val) in enumerate(points):
        low = val <= limit
        if low and high:
            episode += 1
            if shown:
                out["later"] += 1
        high = not low
        if i and (day - first) % step == 0:
            if shown:
                out["reads"] += 1
                out["rows"] += i
                out["kept"][len(stack)] += 1
                spend(points, prev, i, limit, stack, changes, out["cost"])
            if low and episode:
                if shown:
                    votes = claims(points[:i], prev, limit, stack)
                    new = episode > shown
                    need(votes[-1] == new)
                    record(out["all"], votes, new)
                    if day - points[prev][0] == i - prev:
                        record(out["complete"], votes, new)
                    gain |= new and not votes[1]
                    seen |= new
                else:
                    out["first"] += 1
                shown = episode
            prev = i
        while stack and stack[-1][1] <= val:
            stack.pop()
        stack.append((day, val))
        if i and val != points[i - 1][1]:
            changes += 1
    out["seen_pairs"] += seen
    out["extra_pairs"] += gain


def matrix(panel):
    stats = {(r, s): empty() for r in (95, 100) for s in (3, 7, 14)}
    shops = {key: Counter() for key in stats}
    for (shop, _), prices in panel.items():
        points = [(i, v) for i, v in enumerate(prices) if v > 0]
        if (
            len(points) < 2
            or min(points, key=lambda p: p[1])[1] == max(points, key=lambda p: p[1])[1]
        ):
            continue
        for key, out in stats.items():
            before = out["extra_pairs"]
            replay(points, *key, out)
            if out["extra_pairs"] > before:
                shops[key][shop] += 1
    for key, out in stats.items():
        out["extra_stores"] = len(shops[key])
        out["max_extra_pairs_per_store"] = max(shops[key].values(), default=0)
    return {f"{r}_{s}": v for (r, s), v in stats.items()}


def collect(cache):
    data = {"plan": digest(PLAN), "cost_plan": digest(COST)}
    for q, m in (("q1", 1), ("q2", 4)):
        panel, meta = read(cache, m)
        data[q] = {"meta": meta, "runs": matrix(panel)}
        del panel
    return json.loads(json.dumps(data))


def verify(data):
    need(data["plan"] == PLAN_HASH == digest(PLAN))
    need(data["cost_plan"] == COST_HASH == digest(COST))
    for q in ("q1", "q2"):
        runs = data[q]["runs"]
        need(set(runs) == {f"{r}_{s}" for r in (95, 100) for s in (3, 7, 14)})
        for out in runs.values():
            need(out["reads"] == sum(out["kept"].values()))
            c = out["cost"]
            need(c["requests"] <= out["reads"] and c["peak"] <= out["reads"])
            need(c["changed"] <= c["delta"] <= out["rows"])
            need(c["changed"] <= c["public_changes"] <= out["rows"])
            need(
                out["first"]
                >= out["seen_pairs"]
                >= out["extra_pairs"]
                >= out["extra_stores"]
            )
            need(out["later"] >= out["all"]["new"] >= out["complete"]["new"])
            for kind in ("complete", "all"):
                t = Counter(out[kind])
                need(t["always"] == t["max"] == t["table"] == t["suffix"] == t["new"])
                need(t["same"] == t["max_repeat"] == t["always_repeat"])
                need(t["last"] <= t["dated"] <= t["new"])
                need(
                    t["last"]
                    <= t["one"]
                    <= t["two"]
                    <= t["four"]
                    <= t["eight"]
                    <= t["new"]
                )
                need(
                    all(
                        t[k + "_repeat"] == 0
                        for k in RULES
                        if k not in ("always", "max")
                    )
                )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, default=CACHE)
    p.add_argument("--write", action="store_true")
    p.add_argument("--replay", action="store_true")
    args = p.parse_args()
    if args.write:
        result = collect(args.cache)
        verify(result)
        RESULT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
        print(digest(RESULT))
        return
    need(digest(RESULT) == RESULT_HASH)
    data = json.loads(RESULT.read_text())
    verify(data)
    if args.replay:
        need(data == collect(args.cache))
    print("Encore repeated price checks verified")


if __name__ == "__main__":
    main()
