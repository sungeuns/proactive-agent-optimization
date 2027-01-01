"""Offline coupon-order sensitivity. Stable, synthetic rules only. No timers or Store API."""

import argparse
import json
from itertools import combinations
from math import factorial

from tools import perks

from . import perk_panel as panel

OUT = panel.ROOT / "results/perk-replay.json"
CAPS = (94999, 95000, 99999, 100000, 105000, 109999)
SIZES = (2, 4, 12)
TIME = 1800000000
AT = panel.utc(TIME)
METHODS = ("all", "first", "first_ok", "face", "face_ok", "floor_ok", "prove", "rank")


def unique_terms():
    rows = {}
    for style in panel.STYLES:
        for c in panel.items((style, 12, False)):
            key = (c["kind"], c["amount"], c["minimum"], c["free"], c["sku"])
            rows[key] = c
    return [
        rows[key] | {"code": f"trial{i:02d}"} for i, key in enumerate(sorted(rows), 1)
    ]


def shifts(n):
    for style in panel.STYLES:
        rows = panel.items((style, n, False))
        for i in range(n):
            yield rows[i:] + rows[:i]


def oracle(c):
    # Fixed synthetic terms. Independent of the optimizer's discount and rank code.
    if c["sku"] != "LAMP" or c["minimum"] > 110000:
        return None
    saving = c["amount"] * (1100 if c["kind"] == "percent" else 1)
    return 110000 - saving + (15000 if saving > 10000 and not c["free"] else 0)


def prepare(rows):
    notice = panel.doc(list(rows), TIME + 5)
    private = {
        "synthetic_approved": True,
        "sku": panel.SKU,
        "ceiling": max(CAPS),
        "expires": panel.utc(TIME + 600),
        "allowed": [r["code"] for r in rows],
    }
    totals = {r["code"]: oracle(r) for r in rows}
    lower = {r["code"]: panel.PRICE - perks.discount(r, panel.PRICE) for r in rows}
    # No ties in the nominal amounts in this finite vocabulary.
    if len(set(lower.values())) != len(rows):
        raise ValueError("Face-order tie would need permutation weighting")
    ordered = sorted(totals, key=lower.get)
    scored = perks.rank(notice, private, AT)["candidates"]
    ranked = [(r["code"], r["estimate"]) for r in scored]
    if any(totals[r["code"]] != r["estimate"] for r in scored):
        raise ValueError("Inconsistent estimated cost")
    return notice, private, totals, lower, ordered, ranked


def empty():
    return {
        "groups": 0,
        "none": 0,
        "single": 0,
        "multiple": 0,
        "by": {
            m: {
                "quotes": 0,
                "quotes_none": 0,
                "found": 0,
                "cheapest": 0,
                "extra_krw": 0,
            }
            for m in METHODS
        },
    }


def add(out, data, cap, uniform):
    notice, private, totals, lower, ordered, ranked = data
    n = len(totals)
    good = {k: v for k, v in totals.items() if v is not None and v <= cap}
    count = len(good)
    best = min(good.values(), default=None)
    weight = factorial(n) if uniform else 1
    out["groups"] += 1
    out["none" if not count else "single" if count == 1 else "multiple"] += 1

    def score(method, spent, answer):
        bucket = out["by"][method]
        bucket["quotes"] += spent * weight
        if not count:
            bucket["quotes_none"] += spent * weight
        if answer is not None:
            bucket["found"] += weight
            bucket["cheapest"] += weight * (answer == best)
            bucket["extra_krw"] += weight * (answer - best)

    score("all", n, best)
    if uniform:
        # In all n! permutations, first position is uniform among n, first hit among k.
        # There are k+1 gaps for n-k misses, so the initial gap has mean (n-k)/(k+1).
        for name, den, attempts in (
            ("first", n, weight),
            (
                "first_ok",
                max(1, count),
                weight * (n + 1) // (count + 1) if count else weight * n,
            ),
        ):
            bucket = out["by"][name]
            bucket["quotes"] += attempts
            if not count:
                bucket["quotes_none"] += attempts
            bucket["found"] += weight // den * count
            bucket["cheapest"] += weight // den * sum(v == best for v in good.values())
            bucket["extra_krw"] += weight // den * sum(v - best for v in good.values())
    else:
        score("first", 1, good.get(next(iter(totals))))
        index = next((i for i, k in enumerate(totals, 1) if k in good), n)
        score("first_ok", index, next(iter(good.values()), None))
        # Check the prefix optimization against the real shortcut at every shift and cap.
        chosen = panel.choose("typed", notice, private | {"ceiling": cap}, AT, False)
        if chosen != [k for k, estimate in ranked if estimate <= cap][:1]:
            raise ValueError("Ceiling changed the ranking")
    score("face", 1, good.get(ordered[0]))
    hit = next((i for i, k in enumerate(ordered, 1) if k in good), n)
    score("face_ok", hit, good.get(ordered[hit - 1]))

    # Same disclosed SKU and minimum controls. Nonnegative delivery gives a lower
    # bound. Continue past the first hit only while a strict improvement is possible.
    valid = {
        r["code"]
        for r in notice["coupons"]
        if r["sku"] == notice["sku"] and r["minimum"] <= notice["price"]
    }
    spent = 0
    winner = None
    first = None
    for key in ordered:
        if lower[key] > cap or (winner is not None and lower[key] >= winner):
            break
        if key not in valid:
            continue
        spent += 1
        if key in good and (winner is None or good[key] < winner):
            winner = good[key]
            if first is None:
                first = (spent, winner)
    score("floor_ok", *(first or (spent, None)))
    score("prove", spent, winner)
    picked = next((key for key, estimate in ranked if estimate <= cap), None)
    if winner != best or good.get(picked) != best:
        raise ValueError("Wrong minimum")
    score("rank", int(picked is not None), good.get(picked))


def evaluate(groups, n, uniform):
    result = {str(cap): empty() for cap in CAPS}
    for rows in groups:
        if len(rows) != n:
            raise ValueError("Unexpected group size")
        data = prepare(rows)
        for cap in CAPS:
            add(result[str(cap)], data, cap, uniform)
    for stats in result.values():
        for bucket in stats["by"].values():
            for key, x in bucket.items():
                q = factorial(n) if uniform else 1
                bucket[key] = x // q if x % q == 0 else round(x / q, 4)
    return result


def report():
    terms = unique_terms()
    return {
        "term_count": len(terms),
        "ceilings": list(CAPS),
        "shifts": {str(n): evaluate(shifts(n), n, False) for n in SIZES},
        "sets": {str(n): evaluate(combinations(terms, n), n, True) for n in SIZES},
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--write", action="store_true")
    options = cli.parse_args()
    payload = json.dumps(report(), indent=2, sort_keys=True) + "\n"
    if options.write:
        with OUT.open("x") as f:
            f.write(payload)
    elif OUT.read_text() != payload:
        raise ValueError("Saved report differs from replay")
    print(OUT.name)
