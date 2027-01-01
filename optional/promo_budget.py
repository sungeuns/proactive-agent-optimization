"""Post-hoc sensitivity replay of the measured cart controls, with no network or orders."""

import json
from fractions import Fraction
from hashlib import sha256
from itertools import combinations
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "results/promo-woo.json"
OUTPUT = ROOT / "results/promo-budget.json"
CAPS = (89999, 90000, 95000, 97500, 99999, 100000, 104999, 105000, 110000)
N = 12


def check(ok):
    if not ok:
        raise ValueError("Unexpected cart controls or replay counts")


def data(source):
    rows = json.loads(source.read_bytes())["rows"]
    check(len(rows) >= N + 1)
    outcomes = []
    for i, r in enumerate(rows[: N + 1], 1):
        added = i <= N
        check(r["case"] == (["add", i, 0] if added else ["absent", 0, 0]))
        check(r["orders"] == 0 and r["local"]["approval"]["ceiling"] == 100000)
        initial = r["docs"][0]
        if i == 1:
            before = initial
            codes = [c["code"] for c in before["coupons"]]
            check(
                len(set(codes)) == N and not any(c["free"] for c in before["coupons"])
            )
        check(
            before | {"until": initial["until"]} == initial
            and initial["price"] == 110000
            and initial["shipping"] == 15000
        )
        check(len(r["docs"]) == 1 + added)
        updated = r["docs"][-1]
        expected = [x | {"free": j == i} for j, x in enumerate(initial["coupons"], 1)]
        check(initial | {"coupons": expected} == updated)
        check([c["code"] for c in updated["coupons"]] == codes)
        check(
            [j for j, c in enumerate(updated["coupons"], 1) if c["free"]]
            == ([i] if added else [])
        )
        check([c["code"] for c in r["control"]] == codes)
        totals = []
        for x in r["control"]:
            q = x["quote"]
            check(
                q["status"] == "ready"
                and q["currency"] == "KRW"
                and q["sku"] == "LAMP"
                and q["coupon_applied"]
                and q["count"] == 1
                and q["tax"] == 0
            )
            totals.append(q["total"])
        outcomes.append(totals)
        check(predict(updated) == totals)
    return before, outcomes


def predict(doc):
    # The fixture has one unit, fixed cart coupons, and a free-shipping threshold.
    values = []
    for x in doc["coupons"]:
        check(x["kind"] == "fixed_cart" and x["minimum"] == 0)
        subtotal = doc["price"] - x["amount"]
        values.append(
            subtotal
            + (0 if x["free"] or subtotal >= doc["threshold"] else doc["shipping"])
        )
    return values


def attempt(order, totals, cap, budget):
    for n, i in enumerate(order[:budget], 1):
        if totals[i] <= cap:
            return 1, n
    return 0, min(len(order), budget)


def replay(before, outcomes, cap):
    lower = [before["price"] - c["amount"] for c in before["coupons"]]
    rank = [j for j in sorted(range(N), key=lambda j: lower[j]) if lower[j] <= cap]
    curve = []
    for b in range(N + 1):
        hits = checks = no_change = 0
        for j, totals in enumerate(outcomes):
            won, calls = attempt(rank, totals, cap, b)
            if j == N:
                no_change = calls
                continue
            hits += won
            checks += calls
        curve.append([hits, checks, no_change])
    # Rank the final document by its estimate. Control quotes determine success.
    winners = typed_calls = 0
    for j, totals in enumerate(outcomes):
        flags = [c | {"free": i == j} for i, c in enumerate(before["coupons"])]
        known = predict(before | {"coupons": flags})
        viable = [
            k for k in sorted(range(N), key=lambda k: known[k]) if known[k] <= cap
        ]
        ok, work = attempt(viable, totals, cap, 1)
        check(ok == int(min(totals) <= cap))
        if j < N:
            winners += ok
            typed_calls += work
        else:
            absent = [ok, work]
    check(curve[-1][0] == winners)
    return {
        "max_viable_codes": len(rank),
        "face_curve": curve,
        "eligible_changes": winners,
        "feed_calls": typed_calls,
        "unchanged_feed": absent,
        "min_budget_for_all": next(k for k, x in enumerate(curve) if x[0] == winners),
    }


def scenario(curve, b, p, r, heavy):
    # Single eligible code for each changed case at 100,000. heavy=chance of first
    # ranked coupon, remaining probability uniform over other eleven coupons.
    weights = [heavy] + [(1 - heavy) / (N - 1)] * (N - 1)
    seen = sum(weights[:b])
    probes = sum(min(i, b) * v for i, v in enumerate(weights, 1))
    check(curve[b][0] == b and curve[b][2] == b)
    if heavy == Fraction(1, N):
        check(probes == Fraction(curve[b][1], N))
    blind = p * probes + (1 - p) * b
    signal = p * r
    # Positive signal only: if silent, either stop or fall back to blind order.
    return {
        "budget": b,
        "change": float(p),
        "timely": float(r),
        "first_weight": float(heavy),
        "blind_hit": float(p * seen),
        "blind_calls": float(blind),
        "signal_hit": float(signal),
        "signal_calls": float(signal),
        "fallback_hit": float(signal + p * (1 - r) * seen),
        "fallback_calls": float(signal + p * (1 - r) * probes + (1 - p) * b),
        "fallback_break_even": float(signal * (probes - 1)),
    }


def subsets(before, outcomes):
    # Reuse the same quotes, never estimate a new price or combine coupons.
    rank = sorted(range(N), key=lambda j: -before["coupons"][j]["amount"])
    result = []
    for size in range(1, N + 1):
        sets = hits = calls = feed = 0
        for selection in combinations(rank, size):
            sets += 1
            for j in selection:
                ok, cost = attempt(selection, outcomes[j], 100000, size)
                hits += ok
                calls += cost
                feed += attempt([j], outcomes[j], 100000, 1)[0]
        check(hits == feed == sets * size and 2 * calls == hits * (size + 1))
        result.append([size, sets, hits, calls])
    return result


def compute(source=SOURCE):
    before, outcomes = data(source)
    caps = {str(c): replay(before, outcomes, c) for c in CAPS}
    main = caps["100000"]["face_curve"]
    check(
        all(
            main[b] == [b, sum(min(i, b) for i in range(1, N + 1)), b]
            for b in range(N + 1)
        )
    )
    base = Fraction(1, N)
    models = [
        scenario(main, b, p, r, heavy)
        for b in (1, 2, 6, 12)
        for p in (0, Fraction(1, 100), Fraction(1, 10), 1)
        for r in (0, Fraction(1, 2), 1)
        for heavy in (base, Fraction(9, 10), 1)
        if (heavy == base or p == 1 and r == 1) and (p != 0 or r == 1)
    ]
    return {
        "controls": {
            "change_cases": N,
            "unchanged_cases": 1,
            "controls_sha256": sha256(
                json.dumps(outcomes, separators=(",", ":")).encode()
            ).hexdigest(),
        },
        "caps": caps,
        "subsets": subsets(before, outcomes),
        "scenarios": models,
    }


if __name__ == "__main__":
    check(compute() == json.loads(OUTPUT.read_bytes()))
    print("Cart budgets and sensitivity grid verified")
