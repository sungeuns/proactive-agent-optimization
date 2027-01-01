"""Matched-cost and finite horizon sensitivity on PriceCatcher post-dismissal paths."""

import json
import sys
from collections import Counter
from fractions import Fraction
from hashlib import sha256

from . import catch_renew_watchtray_ab as ab
from . import catch_renew_watchtray_prior as prior

OUT = prior.OUT.with_name("catch-renew-watchtray-cost.json")
PIN = "92657c3428986dcff43778e5a7f4cc4100bbad4faf853e65fb027d5aa0c983bd"
MONTHS = ("2026-02", "2026-12")
STEPS = {
    "current14": 14,
    "history14": 14,
    "advance": 14,
    "extra": 14,
    "pair": 28,
    "current10": 10,
    "current9": 9,
    "current7": 7,
    "current3": 3,
    "daily": 1,
}
need = prior.need


def blank():
    return {
        k: Counter(
            paths=0,
            eligible=0,
            reads=0,
            possible=0,
            hit=0,
            gap=0,
            late=0,
            first=0,
            first_hit=0,
            bytes=0,
        )
        for k in STEPS
    }


def samples(seq, cap, book):
    """seq begins on the uniformly shared first closure day."""
    horizon = len(seq) - 1
    n = sum(i == entry for i, _, _, _, entry in seq[1:])
    prices = [r[2] for r in seq]
    for name, period in STEPS.items():
        total = book[name]
        total["paths"] += period
        total["eligible"] += period * n

    def visit(name, d, last):
        x = book[name]
        x["reads"] += 1
        x["bytes"] += 10
        p = prices[d]
        if not 0 < p <= cap:
            return
        entry = seq[d][4]
        possible = entry > seq[last][0]
        if possible:
            x["possible"] += 1
            x["first"] += not last
        if name == "history14":
            # The latest non-affordable or unobserved day decides. The
            # independently serialized AB packets must yield the same totals.
            boundary = next(
                (prices[i] for i in range(d - 1, last, -1) if not 0 < prices[i] <= cap),
                prices[last],
            )
            alert = boundary > cap
            need(alert == possible)
        else:
            alert = prices[last] > cap
        if alert:
            if entry <= 0:
                x["gap"] += 1
            else:
                need(possible)
                x["hit"] += 1
                x["late"] += entry != seq[d][0]
                x["first_hit"] += not last

    # Across all offsets a regular schedule inspects each day exactly once.
    for d in range(1, horizon + 1):
        for k in (
            "current14",
            "history14",
            "current10",
            "current9",
            "current7",
            "current3",
            "daily",
        ):
            visit(k, d, max(0, d - STEPS[k]))
        # A random pair of adjacent days in each 28-day block. Every day
        # belongs to two offsets, as the first or second member of the pair.
        visit("pair", d, 0)
        visit("pair", d, d - 1)
    for p in range(1, min(horizon, 14) + 1):
        # Fixed public study end. The second slot must already be budgeted.
        visit("advance", p, 0)
        if p + 14 <= horizon:
            next_day = p + 1 if prices[p] > cap else p + 14
            visit("advance", next_day, p)
            if next_day == p + 1:
                book["advance"]["moved"] += 1
        extra = False
        last = 0
        for d in range(p, horizon + 1, 14):
            visit("extra", d, last)
            last = d
            if not extra and prices[d] > cap and d < horizon:
                visit("extra", d + 1, d)
                extra = True
                last = d + 1


def capture():
    data = {}
    for month in MONTHS:
        books = {str(rate): blank() for rate in prior.CAPS}
        for path in prior.daily_series(month):
            start = next((p for _, p, _ in path if p > 0), None)
            if not start:
                continue
            sizes = None
            for rate in prior.CAPS:
                cap = start * rate // 100
                seq, _ = prior.replay(path, cap)
                if not seq:
                    continue
                b = books[str(rate)]
                if sizes is None:
                    values = [r[1] for r in path]
                    sizes = [
                        len(ab.pack(i, p, (), values[max(0, i - 13) : i][::-1])[-2])
                        for i, p in enumerate(values)
                    ]
                first = seq[0][0]
                samples(seq, cap, b)
                b["history14"]["bytes"] += sum(v - 10 for v in sizes[first + 1 :])
        data[month] = books
        print(month, file=sys.stderr, flush=True)
    return {
        "source": ab.PIN,
        "months": data,
        "credit": "Malaysia KPDN and DOSM PriceCatcher, CC BY 4.0. Derived counts, simulated schedules.",
    }


def matched(book):
    """Counterfactual allocation at equal mean response bytes, not a live decision."""

    def mean(name, key):
        return Fraction(book[name][key], STEPS[name])

    target = mean("history14", "bytes")
    lo, hi = mean("current10", "bytes"), mean("current7", "bytes")
    weight = (target - lo) / (hi - lo)
    need(0 <= weight <= 1)
    mixed = {
        k: weight * mean("current7", k) + (1 - weight) * mean("current10", k)
        for k in ("reads", "hit", "gap", "late", "possible", "eligible", "bytes")
    }
    need(mixed["bytes"] == target and mixed["eligible"] == book["daily"]["eligible"])
    return weight, mixed


def verify(data):
    need(data["source"] == ab.PIN and set(data["months"]) == set(MONTHS))
    original = ab.frozen()["groups"]
    for month, groups in data["months"].items():
        need(set(groups) == {"90", "98"})
        for rate, b in groups.items():
            reference = original[month][rate]
            a = b["current14"]
            h = b["history14"]
            need(set(b) == set(STEPS))
            for method, period in STEPS.items():
                v = b[method]
                need(all(type(x) is int and x >= 0 for x in v.values()))
                need(
                    v["eligible"] == period * b["daily"]["eligible"]
                    and v["paths"] == period * b["daily"]["paths"]
                )
                need(v["late"] <= v["hit"] <= v["possible"] <= v["eligible"])
                need(
                    v["first_hit"] <= v["first"] <= v["possible"]
                    and v["hit"] + v["gap"] <= v["reads"]
                )
                if method != "history14":
                    need(v["bytes"] == 10 * v["reads"] and v["first_hit"] == 0)
                if method in (
                    "current14",
                    "current7",
                    "current3",
                    "history14",
                    "daily",
                ):
                    ref = ab.combine(reference[str(period)])
                    p = ref["policies"][
                        "compressed" if method == "history14" else "current"
                    ]
                    for key in ("eligible", "paths", "possible", "reads"):
                        need(v[key] == ref["counts"][key])
                    for key in ("bytes", "hit", "gap", "late"):
                        need(v[key] == p[key])
            need(
                a["reads"] == b["advance"]["reads"] == h["reads"]
                and b["pair"]["reads"] == 2 * a["reads"]
            )
            need(a["reads"] <= b["extra"]["reads"] <= a["reads"] + a["paths"])
            need(
                h["hit"] == h["possible"]
                and h["first"] == a["first"]
                and a["hit"] <= h["hit"] - h["first"]
            )
            matched(b)
    return data


def frozen():
    raw = OUT.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return verify(json.loads(raw))


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--raw"]))
    result = frozen()
    if sys.argv[1:]:
        need(capture() == result)
    for month, rates in result["months"].items():
        for rate, b in rates.items():
            weight, mix = matched(b)
            print(month, rate, "eligible", b["daily"]["eligible"])
            for k, period in STEPS.items():
                print(
                    k,
                    *(
                        round(b[k][field] / period, 2)
                        for field in ("reads", "bytes", "hit", "gap")
                    ),
                )
            print(
                "matched",
                round(float(weight), 4),
                *(round(float(mix[k]), 2) for k in ("reads", "bytes", "hit", "gap")),
            )
