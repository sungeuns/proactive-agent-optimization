"""Offline replay of whole stale responses, with independent discovery and final checks."""

import hashlib
import json
import sys
from collections import Counter
from datetime import date
from fractions import Fraction
from itertools import pairwise
from math import comb
from typing import NamedTuple

from . import catch_notice_history as prior

ROOT = prior.ROOT
BASE = ROOT / "results/measured"
FILE = BASE / "catch-echo-replay.json"
PLAN = ROOT / "research/catch-echo-replay-plan.ko.md"
PINS = {
    PLAN: "7824a6bac9eefb05905355f3deb909349773e150f84e6b913632e512b6004295",
    prior.panel.OUT: "5abed4ab5e18d0a08738c221cde28e8415126160bb565de74541f5c91a3110db",
    prior.FILE: "0af8d610bc1f1753424c038a609e8b73986debfb0335a547e23b22a6008c6542",
    BASE
    / "catch-fare-shop.json": "68908d9bb01b8af25410cbe3b6815d46324f8a45808c22097887e4b5437d1fba",
    BASE
    / "catch-pool-shop.json": "b07c00ed2520e87163428f9e99f3514e24164ecbbe6fce82a772fddbbf92094d",
}
MODES = (
    "origin",
    "conditional",
    "stale",
    "reject",
    "retry",
    "retry_stale",
    "rewrapped",
    "positive_only",
    "reopen_group",
    "include_expired",
)


def need(ok):
    if not ok:
        raise ValueError("Invalid whole-response replay")


class Transition(NamedTuple):
    # Previous eligibility at issuance, previous eligibility today, current eligibility.
    before: object
    cached: object
    current: object
    n: int


class Batch(NamedTuple):
    rows: list
    changed: bool
    cached_bytes: int | None = None
    current_bytes: int | None = None
    duration: int | None = None


def panels(groups, days):
    dates = list(map(date.fromisoformat, days))
    dates = [(d - dates[0]).days for d in dates]
    prior.validate(groups, dates)
    for group in groups:
        seen = [i for i, v in enumerate(group[0][0]) if v != "branch"]
        for previous, t in pairwise(seen):
            rows = []
            changed = False
            for path, count in group:
                old, now = path[previous], path[t]
                changed |= old != now
                before = old if isinstance(old, list) else None
                cached = before if before and before[3] > dates[t] else None
                current = now if isinstance(now, list) else None
                rows.append(Transition(before, cached, current, count))
            yield Batch(rows, changed)


class View(NamedTuple):
    raw: str
    start: int
    end: int
    products: dict


def view(raw, start, end, bills, size):
    """Check the public feed against fresh independent single-item cart receipts."""
    need(start <= end)
    amounts = {}
    for bill in bills:
        sku = bill["sku"]
        actual = bill["unit"], bill["fee"], bill["total"]
        need(
            bill["qty"] == 1 and bill["on_sale"] and actual[0] + actual[1] == actual[2]
        )
        need(amounts.setdefault(sku, actual) == actual)
    products = {}
    for product in json.loads(raw):
        sku = product["sku"]
        need(sku not in products and sku in amounts)
        need(
            product["on_sale"] and product["is_purchasable"] and product["is_in_stock"]
        )
        need(product["prices"]["currency_code"] == "KRW")
        unit, fee, total = amounts[sku]
        need(unit == int(product["prices"]["price"]))
        ext = product["extensions"]
        if size == 100:
            need(ext["offerwatch_fare"]["kr_guest"] == fee)
        else:
            need(size == 6 and fee == 4000)
        window = ext["offerwatch_notice"]
        begin, until = window["start"] * 1000, window["end"] * 1000
        need(begin <= start <= end < until)
        products[sku] = (unit, fee, total, begin, until)
    need(len(products) == size == len(amounts))
    return View(raw, start, end, products)


def shops(fare, pool):
    for shop in (fare, pool):
        need(shop["versions"]["woocommerce"] == "11.4.1")
        need(shop["before"]["orders"] == shop["after"]["orders"] == 0)
    f = [view(**r["view"], bills=r["full"]["bills"], size=100) for r in fare["rounds"]]
    p = [
        view(
            r["discovery"], r["lookup"], r["seen"], [a["cart"] for a in r["agents"]], 6
        )
        for r in pool["rows"]
        if r["n"] >= 10
    ]
    need(len(f) == 8 and len(p) == 16)
    return f, p


def visits(views, cap):
    for old, now in pairwise(views):
        need(old.end < now.start and old.products.keys() == now.products.keys())
        rows = []
        for sku, previous in old.products.items():
            current = now.products[sku]
            before = previous if previous[2] <= cap else None
            cached = before if before and before[4] > now.end else None
            correct = current if current[2] <= cap else None
            rows.append(Transition(before, cached, correct, 1))
        yield Batch(
            rows,
            old.raw != now.raw,
            len(old.raw.encode()),
            len(now.raw.encode()),
            now.end - now.start,
        )


class Outcome(NamedTuple):
    selection: str
    cached_bodies: int
    origin_calls: int
    origin_bodies: int


class Reply(NamedTuple):
    echo: int
    body: str
    origin: bool


def checked(replies):
    """The reader sees the echo. Body age and origin are for counterfactual scoring only."""
    need(1 <= len(replies) <= 2)
    cache = origin = 0
    for attempt, reply in enumerate(replies, 1):
        origin += int(reply.origin)
        cache += int(not reply.origin)
        if type(reply.echo) is int and reply.echo == attempt:
            return Outcome(reply.body, cache, origin, origin)
    return Outcome("hold", cache, origin, origin)


def decide(mode, changed, has_positive, expired=False):
    """An old whole reply echoes request 0. A successful origin retry echoes request 2."""
    if mode == "origin":
        return Outcome("current", 0, 1, 1)
    if mode == "conditional":
        return Outcome("current" if changed else "cached", 0, 1, int(changed))
    if mode == "stale":
        return Outcome("cached", 1, 0, 0)
    if mode in ("positive_only", "reopen_group", "include_expired"):
        if not has_positive and not (mode == "include_expired" and expired):
            return Outcome("hold", 1, 0, 0)
        return Outcome("selected" if mode == "positive_only" else "current", 1, 1, 1)
    old = Reply(0, "cached", False)
    if mode == "rewrapped":
        return checked([Reply(1, "cached", True)])
    if mode == "reject":
        return checked([old])
    need(mode in ("retry", "retry_stale"))
    return checked([old, Reply(2, "current", True) if mode == "retry" else old])


def count(batch):
    totals = Counter()
    for before, cached, current, n in batch.rows:
        totals.update(
            items=n,
            eligible=n * (current is not None),
            entered=n * (before is None and current is not None),
            expired=n * (before is not None and cached is None),
            positive=n * (cached is not None),
            stale_exact=n * (cached is not None and current == cached),
            wrong_terms=n
            * (cached is not None and current is not None and current != cached),
            invalid=n * (cached is not None and current is None),
        )
    return totals


def score(batch, totals, mode):
    outcome = decide(
        mode, batch.changed, bool(totals["positive"]), bool(totals["expired"])
    )
    held = outcome.selection == "hold"
    stale = outcome.selection == "cached"
    wrong = totals["invalid"] + totals["wrong_terms"] if stale else 0
    if held:
        exact = 0
    elif stale:
        exact = totals["stale_exact"]
    elif outcome.selection == "selected":
        exact = totals["stale_exact"] + totals["wrong_terms"]
    else:
        exact = totals["eligible"]
    bodies = outcome.cached_bodies + outcome.origin_bodies
    result = {
        "exact": exact,
        "wrong": wrong,
        "missed": totals["eligible"] - exact,
        "new_exact": totals["entered"] if outcome.selection == "current" else 0,
        "calls": outcome.cached_bodies + outcome.origin_calls,
        "origin": outcome.origin_calls,
        "bodies": bodies,
        "rows": bodies * totals["items"],
    }
    if batch.current_bytes is not None:
        result["bytes"] = (
            bodies * batch.cached_bytes
            if mode == "rewrapped"
            else outcome.cached_bodies * batch.cached_bytes
            + outcome.origin_bodies * batch.current_bytes
        )
    return result


def split(totals, k):
    """Uniform shuffles inside a single observed group, then consecutive blocks of size k."""
    n, p = totals["items"], totals["positive"]
    hidden = totals["eligible"] - totals["stale_exact"] - totals["wrong_terms"]
    need(0 < k <= 100 and 0 <= totals["entered"] <= hidden <= n - p)
    blocks, rest = divmod(n, k)
    calls = missed = new_missed = 0
    for size, times in ((k, blocks), (rest, int(rest > 0))):
        if times:
            none = Fraction(comb(n - p, size), comb(n, size))
            calls += times * (2 - none)
            # Given no positive, the block is uniform among the n-p nonpositives.
            if n > p:
                weight = times * none * size / (n - p)
                missed += hidden * weight
                new_missed += totals["entered"] * weight
    return {"calls": calls, "missed": missed, "new_missed": new_missed}


def replay(batches):
    stats = Counter()
    by_mode = {m: Counter() for m in MODES}
    deadlines = {}
    sizes = {k: Counter() for k in (1, 5, 10, 20, 50, 100)}
    for batch in batches:
        totals = count(batch)
        stats.update(totals)
        stats.update(visits=1, changed=int(batch.changed))
        for mode in MODES:
            by_mode[mode].update(score(batch, totals, mode))
        for k, counter in sizes.items():
            counter.update(split(totals, k))
        if batch.duration is not None:
            for budget in (300, 500):
                for delay in (0, 50, 100):
                    timely = batch.duration + delay <= budget
                    deadlines.setdefault(f"{budget}-{delay}", Counter()).update(
                        ready=int(timely),
                        exact=totals["eligible"] * timely,
                        new_exact=totals["entered"] * timely,
                    )
    normal = by_mode["origin"]
    need(
        normal["exact"] == by_mode["conditional"]["exact"] == by_mode["retry"]["exact"]
    )
    need(sizes[100]["calls"] == by_mode["reopen_group"]["calls"])
    need(sizes[100]["missed"] == by_mode["reopen_group"]["missed"])
    need(sizes[1]["missed"] == by_mode["positive_only"]["missed"])
    expected = {
        str(p): {
            mode: {
                k: ((100 - p) * normal[k] + p * v) / 100
                for k, v in by_mode[mode].items()
            }
            for mode in ("stale", "reject", "retry")
        }
        for p in (1, 10)
    }
    return {
        "context": stats,
        "all_stale": by_mode,
        "expected": expected,
        "timing": deadlines,
        "uniform_blocks": {
            str(k): {m: round(float(v), 6) for m, v in values.items()}
            for k, values in sizes.items()
        },
    }


def run():
    need(all(prior.digest(p) == pin for p, pin in PINS.items()))
    evidence = json.loads(prior.FILE.read_bytes())["evidence"]
    need(hashlib.sha256(prior.encode(evidence)).hexdigest() == prior.EVIDENCE_HASH)
    fare, pool = shops(
        *[
            json.loads((BASE / f"catch-{name}-shop.json").read_bytes())
            for name in ("fare", "pool")
        ]
    )
    results = {
        k: replay(panels(evidence[k], prior.prior.calendar(k))) for k in prior.BLOCKS
    }
    results["pool"] = replay(visits(pool, 100000))
    for cap in (90000, 95000, 100000):
        results[f"fare_{cap}"] = replay(visits(fare, cap))
    return {
        "inputs": {str(p.relative_to(ROOT)): h for p, h in PINS.items()},
        "history_credit": {
            "source": "OpenIsraeliSupermarkets daily-publish-supermarket-data and erlichsefi Israeli Supermarkets 2024",
            "sources": [
                "https://github.com/OpenIsraeliSupermarkets/daily-publish-supermarket-data",
                "https://www.kaggle.com/datasets/erlichsefi/israeli-supermarkets-2024",
            ],
            "license": "https://creativecommons.org/licenses/by-nc-sa/3.0/igo/",
            "changes": "Replayed stale group responses from anonymous candidate equality histories.",
        },
        "results": results,
    }


def verify(saved):
    need(prior.encode(saved) == prior.encode(run()))


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--write"]))
    if sys.argv[1:]:
        data = prior.encode(run()) + b"\n"
        with FILE.open("xb") as output:
            output.write(data)
    verify(json.loads(FILE.read_bytes()))
    print("Verified stale-response discovery and recovery replay.")
