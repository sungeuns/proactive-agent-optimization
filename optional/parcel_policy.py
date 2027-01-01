"""Bouquet Fees. Exact synthetic probabilities, no network or customer records."""

import argparse
import json
from collections import Counter
from fractions import Fraction
from itertools import product
from pathlib import Path

REPORT = Path(__file__).resolve().parents[1] / "results/parcel-policy.json"
SIZES = (1, 3, 10, 50, 100)
# Percent charged at opt-in, waive shock, charge shock, stale publication.
PROFILES = {
    "stable": (80, 0, 0, 10),
    "waiver": (80, 20, 0, 10),
    "charge": (80, 0, 20, 10),
    "fresh": (80, 5, 20, 0),
    "lag1": (80, 5, 20, 1),
    "lag10": (80, 5, 20, 10),
    "lag50": (80, 5, 20, 50),
    "frozen": (80, 5, 20, 100),
    "rare_free": (99, 1, 99, 0),
    "rare_lag": (99, 1, 99, 10),
    "many_free": (20, 20, 5, 10),
}
MODES = ("iid", "policy", "snapshot", "both")
RULES = ("fixed", "remember", "public", "first", "strict", "hold", "inspect")


def worlds(profile, mode):
    """Mixture of IID rows. Draw shared policy/publication failures only once."""
    q, waive, charge, lag = profile
    if mode not in MODES or min(profile) < 0 or max(q, waive + charge, lag) > 100:
        raise ValueError("invalid assumptions")
    fees = ((True, q), (False, 100 - q))
    shocks = ((False, waive), (True, charge), (None, 100 - waive - charge))
    lags = ((True, lag), (False, 100 - lag))

    def split(pairs, shared):
        if shared:
            return [(Fraction(w, 100), [(key, 1)]) for key, w in pairs if w]
        return [(Fraction(1), pairs)]

    for (a, changes), (b, delays) in product(
        split(shocks, mode in ("policy", "both")),
        split(lags, mode in ("snapshot", "both")),
    ):
        rows = Counter()
        for (old, x), (change, y), (late, z) in product(fees, changes, delays):
            actual = old if change is None else change
            posted = old if late else actual
            if x * y * z:
                rows[old, posted, late, actual] += x * y * z
        yield a * b, rows


def action(rule, position, old, posted, late):
    """Decision before seeing the actual cart. Only hold/inspect know lag."""
    if rule == "fixed" or (rule == "first" and position == 0):
        return "try"
    if rule == "remember":
        return "skip" if old else "try"
    if rule not in RULES:
        raise ValueError("unknown policy")
    if rule == "strict" and posted:
        return "stop"
    if posted and late and rule in ("hold", "inspect"):
        return "stop" if rule == "hold" else "try"
    return "skip" if posted else "try"


def conditional(rows, n, rule, budget):
    """Exact integer mass over (carts, any affordable item, decision)."""
    states = {(0, False, "open"): 1}
    for position in range(n):
        law = Counter()
        for (old, posted, late, actual), mass in rows.items():
            law[action(rule, position, old, posted, late), actual] += mass
        nxt = Counter()
        for (cost, seen, result), weight in states.items():
            for (opt, paid), mass in law.items():
                used, out = cost, result
                if result == "open" and cost < budget:
                    if opt == "try":
                        used += 1
                        if not paid:
                            out = "lower" if seen else "best"
                    elif opt == "stop":
                        out = "stop"
                # Count true opportunities even if we stopped searching early.
                nxt[used, seen or not paid, out] += weight * mass
        states = nxt
    denom = sum(rows.values()) ** n
    assert sum(states.values()) == denom
    metrics = [0] * 4
    for (used, seen, out), weight in states.items():
        for i, x in enumerate((seen, out == "best", out == "lower", used)):
            metrics[i] += x * weight
    return tuple(Fraction(x, denom) for x in metrics)


def score(profile, mode, n, rule, budget):
    if n < 1 or budget < 1:
        raise ValueError("empty list or cart budget")
    totals = [Fraction(0)] * 4
    for weight, rows in worlds(profile, mode):
        for i, x in enumerate(conditional(rows, n, rule, budget)):
            totals[i] += weight * x
    eligible, best, lower, carts = totals
    assert 0 <= best + lower <= eligible <= 1 and best + lower <= carts <= budget
    return eligible, best, lower, carts, 1 + 3 * carts + best + lower


def informed_memory(profile, n, shared=False):
    """One-cart upper bound on exact choices using registration only.

    Given j initial charged rows, the first charged and first free rows
    dominate later rows of the same type. Ties prefer the first item.
    """
    q, waive, charge, _ = (Fraction(p, 100) for p in profile)
    best = lower = carts = 0
    for j in range(n + 1):
        weight = q**j * (1 - q if j < n else 1)
        first = waive if j else 0
        if j == n:
            first_free = 0
        elif shared and j:
            first_free = 1 - waive - charge
        else:
            first_free = (1 - waive) ** j * (1 - charge)
        best += weight * max(first, first_free)
        if first_free > first:
            lower += weight * (1 - charge - first_free)
        if max(first, first_free):
            carts += weight
    return best, lower, carts, 1 + 3 * carts + best + lower


def redraw_ratio(q, n, t):
    profile = (q, Fraction((100 - q) * t, 100), Fraction(q * t, 100), 0)
    return (1 - Fraction(q, 100) ** n) / informed_memory(profile, n)[0]


def turnover(q, n):
    """First percent of independent redrawing with 10x best vs memory.

    A redraw samples the original fee distribution, preserving the marginal
    charged rate. A higher redraw rate only degrades the old fee signal.
    """

    if redraw_ratio(q, n, 100) < 10:
        return None
    lo, hi = 0, 100
    while lo < hi:
        mid = (lo + hi) // 2
        if redraw_ratio(q, n, mid) >= 10:
            hi = mid
        else:
            lo = mid + 1
    return lo


def crosses(bp, n, budget, rejection=3, listing=1):
    """Fresh public versus fixed under IID. Compare ratios without rounding."""
    d = Fraction(bp, 10000)
    eligible = 1 - d**n
    k = min(n, budget)
    reached = 1 - d**k
    attempts = reached / (1 - d) if d < 1 else k
    blind = 1 + rejection * attempts + reached
    public = listing + (rejection + 1) * eligible
    return (bool(reached) and eligible >= 10 * reached, blind >= 10 * public)


def boundary(n, budget, metric, rejection=3, listing=1):
    # Hit ratio increases with d for d<1 (relative weight shifts to later
    # rows). With unlimited carts, blind cost minus 10x public cost increases:
    # failed attempts increase and the shared success term has weight -9.
    # For smaller budgets in the panel even the absolute maximum is <10.
    if metric == 1 and 2 + rejection * min(n, budget) < 10 * listing:
        return None
    lo, hi = 0, 9999 if metric == 0 else 10000
    if not crosses(hi, n, budget, rejection, listing)[metric]:
        return None
    while lo < hi:
        mid = (lo + hi) // 2
        if crosses(mid, n, budget, rejection, listing)[metric]:
            hi = mid
        else:
            lo = mid + 1
    return lo


def rounded(values):
    return [float(round(x, 10)) for x in values]


def calculate():
    trials = {}
    for name, p in PROFILES.items():
        modes = MODES if name in ("lag10", "rare_lag") else ("iid",)
        for mode in modes:
            for n in SIZES:
                row = {}
                for rule, k in product(RULES, (1, 2)):
                    eligible, *values = score(p, mode, n, rule, k)
                    row["eligible"] = rounded([eligible])[0]
                    row[rule + str(k)] = rounded(values)
                row["memory_prior1"] = rounded(
                    informed_memory(p, n, mode in ("policy", "both"))
                )
                trials[f"{name}/{mode}/{n}"] = row
    thresholds = {}
    for n in SIZES:
        thresholds[n] = {
            "best_1_2": [boundary(n, k, 0) for k in (1, 2)],
            "redraw_pct_vs_memory_prior1": {q: turnover(q, n) for q in (80, 95, 99)},
            "http_1_2_unlimited": [boundary(n, k, 1) for k in (1, 2, n)],
            "cost_unlimited": {
                f"reject{r}_list{p}": boundary(n, n, 1, r, p)
                for r, p in product((1, 3, 6), (1, 2))
            },
        }
    return {
        "synthetic": True,
        "profile_percent": ["initial_fee", "waive", "charge", "stale"],
        "profiles": PROFILES,
        "per_list": ["best", "lower", "carts", "http"],
        "fresh_vs_prior_best_ratio_n100_q95_by_redraw_pct": {
            t: float(round(redraw_ratio(95, 100, t), 8))
            for t in (0, 25, 50, 75, 86, 87, 100)
        },
        "thresholds_bp_unless_pct": thresholds,
        "cases": trials,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    data = json.dumps(calculate(), ensure_ascii=False, indent=2) + "\n"
    if args.write:
        REPORT.write_text(data, encoding="utf-8")
    if REPORT.read_text(encoding="utf-8") != data:
        raise SystemExit("Bouquet Fees policy replay mismatch")
    print("Bouquet Fees policy replay OK")


if __name__ == "__main__":
    main()
