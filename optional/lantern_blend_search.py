"""Local first-feasible-pair CPU comparison, with an optional fresh timing run."""

import hashlib
import json
import platform
import sys
from pathlib import Path
from random import Random
from statistics import median
from time import thread_time_ns

from examples.lantern import blend as demo
from tools import lantern_blend as b
from tools import lantern_duet as t

ROOT = Path(__file__).resolve().parents[1]
FILE = ROOT / "results/measured/lantern-blend-search.json"
SOURCES = (
    "research/lantern-blend-search-plan.ko.md",
    "optional/lantern_blend_search.py",
    "tools/lantern_blend.py",
    "tools/lantern_duet.py",
    "examples/lantern/blend.py",
)
SIZES = (2, 4, 11, 20, 50, 100)
CASES = ("top", "middle", "last", "over", "shuffled", "subset")
STAGES = ("search", "read", "render")
ROUNDS = 9


def require(ok):
    if not ok:
        raise ValueError("Inconsistent Blend timing or choice")


def direct(plan, offer, limit):
    """Same price lookup as best(), short circuit at the first affordable pair."""
    if offer["scope"] != "pool":
        return None
    prices = {i: p for i, _, p, active in offer["items"] if active}
    available = [
        (i, prices[w.item]) for i, w in enumerate(plan.watches) if w.item in prices
    ]
    if len(available) < 2:
        return None
    bound = plan.watches[0].ceiling + offer["discount"] * (limit or 3)
    for i, price in available:
        remaining = bound - 2 * price
        for j, p in available:
            if p <= remaining and i != j:
                return i, j
    return None


def fixture(n, case, limit=0):
    ids = tuple(range(51, 51 + n))
    order = list(reversed(ids))
    members = ids
    budget = 297700
    if case == "top":
        budget = 2 * demo.price(order[0]) + demo.price(order[1]) - 15000
    elif case == "middle":
        a = order[n // 2]
        budget = 2 * demo.price(a) + demo.price(52 if a == 51 else 51) - 15000
    elif case == "over":
        budget -= 1
    elif case == "shuffled":
        Random(147 + n).shuffle(order)
    elif case == "subset":
        members = ids[::2]
        budget = 297800
    else:
        require(case == "last")
    plan = demo.grant("html", "first", order=order, ceiling=budget).plan
    offer = demo.terms("html", limit, ids=ids, members=members)
    return plan, offer


def reference(plan, offer):
    # Full enumeration outside the timed region. Never stop on a positive.
    prices = {pid: p for pid, _, p, enabled in offer["items"] if enabled}
    hits = []
    seen = 0
    for i, a in enumerate(plan.watches):
        for j, c in enumerate(plan.watches):
            if i == j or a.item not in prices or c.item not in prices:
                continue
            seen += 1
            total = (
                prices[a.item] * 2
                + prices[c.item]
                - (10000 if offer["limit"] else 15000)
            )
            if total <= a.ceiling:
                hits.append((seen, (i, j)))
    return (hits[0] if hits else (seen, None)), len(hits)


def read(plan, raw):
    offer = t.parse(raw, "html")
    ids = {i: s for i, s, _, _ in offer["items"]}
    require(all(ids[w.item] == w.sku for w in plan.watches))
    return offer


def prepare(n, case, stage):
    plan, offer = fixture(n, case)
    raw = t.render(offer, "html", public=True)
    (visited, rank), hits = reference(plan, offer)
    if stage == "search":
        loops = max(10, 2000 // n)

        def run(fn):
            return fn(plan, offer, offer["limit"])
    elif stage == "path":
        require(case == "last")
        _, old = fixture(n, case, 2)
        require(reference(plan, old)[1] == 0)
        old_raw = t.render(old, "html", public=True)
        loops = 3

        def run(fn):
            for body in (old_raw, old_raw, raw):
                data = read(plan, body)
                winner = fn(plan, data, data["limit"])
                require(winner == (rank if body == raw else None))
            require(read(plan, raw) == data)
            return winner
    else:
        require(stage in ("read", "render"))
        loops = max(4, 160 // n)

        def run(fn):
            body = t.render(offer, "html", public=True) if stage == "render" else raw
            data = read(plan, body)
            return fn(plan, data, data["limit"])

    require(run(direct) == rank == run(b.best))
    meta = {
        "n": n,
        "case": case,
        "stage": stage,
        "loops": loops,
        "visited": visited,
        "hits": hits,
        "rank": None if rank is None else list(rank),
    }
    return meta, run


def measure(run, loops):
    samples = [[], []]
    for method in (direct, b.best):
        for _ in range(3):
            run(method)
    for k in range(ROUNDS):
        for idx in (k % 2, 1 - k % 2):
            method = (direct, b.best)[idx]
            start = thread_time_ns()
            for _ in range(loops):
                run(method)
            samples[idx].append(thread_time_ns() - start)
    return samples


def specs():
    for n in SIZES:
        for case in CASES:
            for stage in STAGES:
                yield n, case, stage
        if n in (20, 100):
            yield n, "last", "path"


def sources():
    return {p: hashlib.sha256((ROOT / p).read_bytes()).hexdigest() for p in SOURCES}


def benchmark():
    rows = []
    for spec in specs():
        meta, run = prepare(*spec)
        rows.append({**meta, "ns": measure(run, meta["loops"])})
    return {
        "python": platform.python_version(),
        "clock": "thread_time_ns",
        "sources": sources(),
        "rows": rows,
    }


def check(doc):
    require(set(doc) == {"python", "clock", "sources", "rows"})
    require(
        doc["sources"] == sources()
        and doc["clock"] == "thread_time_ns"
        and isinstance(doc["python"], str)
    )
    rows = {}
    for spec, row in zip(specs(), doc["rows"], strict=True):
        meta, _ = prepare(*spec)
        times = row["ns"]
        require(
            json.dumps(row, sort_keys=True)
            == json.dumps({**meta, "ns": times}, sort_keys=True)
        )
        require(
            type(times) is list
            and len(times) == 2
            and all(
                type(series) is list
                and len(series) == ROUNDS
                and all(type(x) is int and x > 0 for x in series)
                for series in times
            )
        )
        a, c = (median(series) / meta["loops"] / 1000 for series in times)
        rows[spec] = (a, c, a / c)
    return rows


def main():
    if sys.argv[1:] == ["--measure"]:
        print(
            json.dumps(
                benchmark(), ensure_ascii=False, sort_keys=True, separators=(",", ":")
            )
        )
        return
    if len(sys.argv) != 1:
        raise SystemExit("Use --measure for a new CPU run")
    doc = json.loads(FILE.read_bytes())
    rows = check(doc)
    print(
        "Recorded Python",
        doc["python"],
        "median thread CPU microseconds, direct / best",
    )
    for (n, case, stage), (a, c, ratio) in rows.items():
        print(n, case, stage, f"{a:.2f}", f"{c:.2f}", f"{ratio:.2f}x")


if __name__ == "__main__":
    main()
