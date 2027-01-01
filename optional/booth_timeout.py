"""Replay callback loss at different boundaries. No individual timelines persisted."""

import argparse
import json
from collections import Counter, defaultdict
from fractions import Fraction
from pathlib import Path

from tools.sale_times import require, unique

from . import booth_transfer as base
from . import booth_wire as wire
from .fold import digest

old = base.old
PLAN = base.PLAN.with_name("booth-timeout-plan.ko.md")
OUT = base.OUT.with_name("booth-timeout.json")
PIN = "304cdf25dc5173a731ad272c8471c06cb5913559d42a6b951eee7303fdd3d9ae"
MODES = ("keep", "next", "duplicate")
LIMITS = (700, 750, 800, 850)


def sample(users, books, issued):
    c = Counter(dict.fromkeys(("first", "second", "posts", "receipts", "before"), 0))
    overlap = {k: Counter() for k in MODES}
    impact = {k: Counter() for k in MODES}
    for watches in users:
        needed, before, receipts = set(), set(), set()
        by_mode = {k: defaultdict(set) for k in ("keep", "next")}
        for sku, cap, _ in watches:
            due = [row[0] for row in books[sku] if row[3] <= cap]
            sends = sorted(issued[sku])
            require(all(t in sends for t in due[:2]))
            if not due:
                needed.update(sends)
                before.update(sends)
                continue
            first = due[0]
            receipts.add(first)
            c["first"] += 1
            c["second"] += int(len(due) > 1)
            needed.update(t for t in sends if t <= first)
            before.update(t for t in sends if len(due) == 1 or t <= due[1])
            later = [t for t in sends if t > first]
            by_mode["keep"][first].update(later)
            by_mode["next"][first].update(later[:1])
        c["posts"] += len(needed)
        c["before"] += len(before)
        c["receipts"] += len(receipts)
        for mode, groups in by_mode.items():
            remaining = [groups[t] - needed for t in receipts]
            triggers = Counter(t for slots in remaining for t in slots)
            overlap[mode].update(triggers.values())
            impact[mode].update(map(len, remaining))
        overlap["duplicate"][1] += len(receipts)
        impact["duplicate"][1] += len(receipts)
    return {
        "counts": dict(c),
        **{
            m: {
                name: {str(k): v for k, v in sorted(hist.items())}
                for name, hist in (("overlap", overlap[m]), ("impact", impact[m]))
            }
            for m in MODES
        },
    }


def window(panel):
    people, daily, slots = panel
    cohort = old.enroll(people, daily)
    path = old.adjust(slots)
    items = {k for _, users in cohort for k, _, _ in users}
    highs = old.anchor.anchors(daily, items)
    books = {
        k: old.basis.announcements(
            path, k, old.pool.assignment("unsignalled-products", k)[0] < 5, 0, 1
        )
        for k in items
    }
    issued = {k: old.schedules(b, highs[k][0])["drop2"] for k, b in books.items()}
    return {
        str(r): sample([w for draw, w in cohort if draw < r], books, issued)
        for r in base.RATES
    }


def observed():
    data = wire.load()
    spans = [
        b - a
        for shop in data["shops"]
        for c in shop["cases"]
        for k, a, b, ok in c["requests"]
        if ok and k in c["shown"]
    ]
    return {
        "n": len(spans),
        "range": [min(spans), max(spans)],
        "late": {str(ms): sum(v > ms for v in spans) for ms in LIMITS},
    }


def sources():
    return {p.name: digest(p) for p in (PLAN, base.OUT, wire.OUT, Path(base.__file__))}


def build(path):
    panels, counts = old.panels(path)
    return {
        "source": old.SHA,
        "sources": sources(),
        "data": counts,
        "local": observed(),
        "windows": {date: window(panel) for date, panel in panels.items()},
    }


def expected(hist, loss):
    loss = Fraction(str(loss))
    require(0 <= loss <= 1)
    return sum(v * (1 - (1 - loss) ** int(k)) for k, v in hist.items())


def threshold(block, budget):
    """Floor the independent loss threshold to basis points. Bound adversarial overlap by a union bound."""
    require(budget >= 0)
    lo, hi = 0, 10001
    while lo + 1 < hi:
        mid = (lo + hi) // 2
        if expected(block["overlap"], Fraction(mid, 10000)) <= budget:
            lo = mid
        else:
            hi = mid
    safe = 0
    for k, v in sorted(block["impact"].items(), key=lambda x: int(x[0]), reverse=True):
        n = min(v, budget // int(k)) if int(k) else v
        safe += n
        if n < v:
            break
        budget -= n * int(k)
    return lo, safe


def rows(data, rate):
    original = base.load()
    for date, win in data["windows"].items():
        c = base.totals(original, 10, rate, date=date)
        cost = base.costs(c, "inline")
        yield date, win[str(rate)], c, cost


def check(data):
    ref = base.load()
    require(
        data["sources"] == sources()
        and data["source"] == old.SHA
        and data["data"] == ref["data"]
    )
    require(data["local"] == observed() and set(data["windows"]) == set(ref["windows"]))
    for rate in base.RATES:
        for _, w, c, p in rows(data, rate):
            n = w["counts"]
            require(n["first"] == c["first"] and n["second"] == c["second"])
            require(n["posts"] == c["after_first"] <= n["before"] <= c["bundles"])
            require(n["receipts"] == c["receipts"] and p["slack"] >= 0)
            for m in MODES:
                a, b = w[m]["impact"], w[m]["overlap"]
                require(sum(a.values()) == n["receipts"])
                require(
                    sum(int(k) * v for k, v in a.items())
                    == sum(int(k) * v for k, v in b.items())
                )
                require(
                    all(type(v) is int and v >= 0 for h in (a, b) for v in h.values())
                )
            require(sum(w["keep"]["overlap"].values()) == c["bundles"] - n["posts"])
            require(sum(w["next"]["overlap"].values()) <= c["bundles"] - n["posts"])


def load():
    require(digest(OUT) == PIN)
    d = json.loads(OUT.read_bytes(), object_pairs_hook=unique)
    check(d)
    return d


def stress(w, c, p):
    """(requests, buyer carts, displays) assuming each failure strikes every first eligible POST."""
    before = (
        p["publish"]
        + w["counts"]["before"]
        - c["after_first"]
        - c["first"]
        + c["second"]
    )
    keep = p["publish"] + c["bundles"] - c["after_first"]
    return {
        "before_device": (before, c["second"], c["second"]),
        "spent_unseen": (keep, c["first"], 0),
        "missing_response": (keep, c["first"], c["first"]),
        "duplicate": (p["publish"] + c["receipts"], c["first"], c["first"]),
    }


def deadlines(data, rate, mode):
    windows = list(rows(data, rate))
    for ms, n in data["local"]["late"].items():
        fraction = Fraction(n, data["local"]["n"])
        costs = [
            p["publish"] + expected(w[mode]["overlap"], fraction)
            for _, w, _, p in windows
        ]
        passed = sum(
            row[3]["poll"] >= 10 * value
            for row, value in zip(windows, costs, strict=True)
        )
        yield int(ms), sum(costs), passed


def report(data):
    print(data["local"])
    for rate in base.RATES:
        for date, w, c, p in rows(data, rate):
            print(
                rate,
                date,
                c["first"],
                c["second"],
                "stress",
                stress(w, c, p),
                "responses",
                c["receipts"],
                "budget",
                p["extra"],
                {
                    m: (
                        sum(w[m]["overlap"].values()),
                        *threshold(w[m], p["slack"] / 10),
                    )
                    for m in MODES
                },
            )
        for mode in MODES:
            print(
                rate,
                mode,
                [
                    (ms, round(float(total), 2), passed)
                    for ms, total, passed in deadlines(data, rate, mode)
                ],
            )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--electronics", type=Path)
    args = parser.parse_args()
    d = load()
    if args.electronics:
        require(build(args.electronics) == d)
    report(d)


if __name__ == "__main__":
    main()
