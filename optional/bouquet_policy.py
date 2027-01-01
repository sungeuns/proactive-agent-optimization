"""Synthetic Bouquet choice arithmetic only. No stores, logs, accounts or requests."""

import argparse
import json
from collections import Counter
from fractions import Fraction
from functools import lru_cache
from itertools import permutations, product
from pathlib import Path

REPORT = Path(__file__).resolve().parents[1] / "results/bouquet-policy.json"
STATES = "-OSNRDXF"
ORDERS = tuple(permutations(range(3)))
CASES = ("OSN", "ON-", "SN-", "--N", "RN-", "DN-", "NNN", "FN-", "X--", "OOO", "---")
BUDGETS = (1, 2, 3)
# Each row is an assumption, not a fit. Columns in STATES order.
PROFILES = {
    "equal": (1, 1, 1, 1, 1, 1, 1, 1),
    "merge_old": (1, 1, 1, 1, 1, 0, 1, 1),
    "many_regular": (65, 10, 5, 4, 1, 4, 10, 1),
    "many_new": (35, 2, 1, 40, 8, 2, 10, 2),
    "persistent": (4, 55, 2, 12, 1, 20, 5, 1),
    "reopening": (10, 4, 1, 4, 60, 6, 10, 5),
    "short": (5, 0, 75, 10, 2, 0, 3, 5),
    "fee_only": (0, 0, 0, 30, 0, 0, 10, 60),
    "fee_vs_return": (0, 1, 1, 1, 33, 1, 3, 60),
    "extreme": (0, 49, 49, 1, 0, 1, 0, 0),
}
MODES = (
    "price",
    "remember",
    "fallback",
    "optimal",
    "middle",
    "fresh",
    "end",
    "remember_end",
    "both",
    "combined",
    "total",
)
EXTRA = ("remember", "fallback", "optimal", "remember_end", "middle", "combined")
METRICS = ("exact", "lower", "carts", "http")
# The earlier regular-price observation exactly between closing and reopening is
# equivalent here to fresh, at the price of one more read per triple.


def require(ok):
    if not ok:
        raise ValueError("invalid Bouquet counterfactual")


def disclose(x):
    """The only permitted price/history features. O, D and R are identical."""
    if x in "-X":
        return "out"
    return "tie" if x in "ODR" else "drop"


@lru_cache(None)
def optimal(features, budget, profile, augmented=False):
    """Exact prior probabilities of being the best product, not merely eligible.

    Products are conditionally independent in each IID profile. Before the
    first success, failures on other SKUs reveal nothing about untested ones.
    The best subset of size B thus covers the B largest winner masses.
    Check that subset in user order to preserve its best rank, stopping on hit.
    """
    weights = dict(zip(STATES, PROFILES[profile], strict=True))
    reach = Fraction(1)
    scores = {}
    for i, observed in enumerate(features):
        if observed == "out":
            continue
        mass = sum(
            w
            for x, w in weights.items()
            if disclose(x) == observed and (not augmented or x not in "ODS")
        )
        require(mass > 0)
        q = Fraction(weights["R" if observed == "tie" else "N"], mass)
        if q and reach:
            scores[i] = q * reach
        reach *= 1 - q
    chosen = sorted(scores, key=lambda i: (-scores[i], i))[:budget]
    return tuple(sorted(chosen))


def candidates(states, mode, budget, profile="equal"):
    require(len(states) == 3 and all(x in STATES for x in states) and mode in MODES)
    require(budget in BUDGETS)
    history = tuple(map(disclose, states))
    base = [i for i, obs in enumerate(history) if obs != "out"]
    if mode == "optimal":
        return optimal(history, budget, profile)
    if mode == "fallback":
        base.sort(key=lambda i: history[i] == "tie")
    if mode in ("remember", "remember_end"):
        base = [i for i in base if history[i] == "drop"]
    if mode == "middle":
        # One extra price observation exactly between clear and restart.
        base = [i for i in base if history[i] == "drop" or states[i] == "R"]
    if mode in ("fresh", "both", "total", "combined"):
        base = [i for i in base if states[i] not in "OD"]
    if mode in ("end", "remember_end", "both", "total", "combined"):
        base = [i for i in base if states[i] != "S"]
    if mode == "combined":
        observed = tuple(x if i in base else "out" for i, x in enumerate(history))
        return optimal(observed, budget, profile, True)
    if mode == "total":
        base = [i for i in base if states[i] != "F"]
    return tuple(base[:budget])


def winner(states):
    return next((i for i, x in enumerate(states) if x in "NR"), None)


def trial(states, mode, budget, profile="equal"):
    checked = 0
    http = 1 + int(mode in EXTRA)
    pick = None
    for i in candidates(states, mode, budget, profile):
        checked += 1
        # An over-cap quote ends after the third cart operation.
        http += 3 if states[i] == "F" else 4
        if states[i] in "NR":
            pick = i
            break
    return pick, checked, http


def score(samples, profile="equal", modes=MODES):
    """Integer-weight table. exact + lower counts any eligible selection."""
    table = {m: [[0] * len(METRICS) for _ in BUDGETS] for m in modes}
    total = eligible = 0
    for states, weight in samples:
        if not weight:
            continue
        require(type(weight) is int and weight > 0)
        correct = winner(states)
        total += weight
        eligible += weight * int(correct is not None)
        for m, rows in table.items():
            for budget, r in zip(BUDGETS, rows, strict=True):
                pick, carts, http = trial(states, m, budget, profile)
                require(pick is None or (states[pick] in "NR" and pick >= correct))
                r[0] += weight * int(pick is not None and pick == correct)
                r[1] += weight * int(pick is not None and pick != correct)
                r[2] += weight * carts
                r[3] += weight * http
    return {"tasks": total, "eligible": eligible, "methods": table}


def weighted(profile):
    weights = dict(zip(STATES, PROFILES[profile], strict=True))
    for a, b, c in product(STATES, repeat=3):
        yield a + b + c, weights[a] * weights[b] * weights[c]


def arrange(groups, orders=ORDERS):
    for states in groups:
        for order in orders:
            yield "".join(states[i] for i in order), 1


def closed_form(profile):
    """Independent count formula for two information levels, in weight units."""
    w = dict(zip(STATES, PROFILES[profile], strict=True))
    good = w["N"] + w["R"]
    bad = w["O"] + w["D"] + w["S"]
    hidden = w["F"]
    t = sum(w.values())
    all_eligible = t**3 - (t - good) ** 3
    levels = {}
    for name, skip, reject in (
        ("price", w["-"] + w["X"], bad + hidden),
        ("both", w["-"] + w["X"] + bad, hidden),
    ):
        accepted = t - skip
        first = t * t + skip * t + skip * skip
        second = first + reject * (t + 2 * skip)
        third = second + reject * reject
        levels[name] = [
            [good * reach, 0, accepted * reach, t**3 + (4 * accepted - hidden) * reach]
            for reach in (first, second, third)
        ]
        require(
            levels[name][2][0] == all_eligible
            and levels[name][1][0] == all_eligible - good * reject**2
        )
    return levels


def independent(profile):
    result = score(weighted(profile), profile)
    m = result["methods"]
    for name, expected in closed_form(profile).items():
        require(m[name] == expected)
    outage = []
    for j in range(3):
        exact = m["both"][j][0]
        require(exact == m["total"][j][0] if j == 2 else exact <= result["eligible"])
        require(
            m["optimal"][j][0]
            >= max(m[k][j][0] for k in ("price", "remember", "fallback"))
        )
        require(
            exact >= max(m[k][j][0] for k in ("price", "fresh", "end", "remember_end"))
        )
        require(m["combined"][j][0] >= max(exact, m["optimal"][j][0]))
        require(
            m["middle"][j][:3] == m["fresh"][j][:3]
            and m["middle"][j][3] == m["fresh"][j][3] + result["tasks"]
        )
        # A shared proof outage suppresses the enhanced run, not price or cart.
        benchmark = max(
            m[k][j][0] for k in ("optimal", "price", "remember", "fallback")
        )
        outage.append([exact - benchmark, exact])
    result["proof_outage_break_even"] = outage
    return result


def symmetric():
    rows = ["".join(group) for group in product(STATES, repeat=3)]
    result = score(arrange(rows))
    by_order = []
    for order in ORDERS:
        one = score(arrange(rows, [order]), modes=("price", "both"))
        by_order.append([one["methods"][k][0][0] for k in ("price", "both")])
    require(len(set(map(tuple, by_order))) == 1)
    result["one_cart_per_order"] = by_order
    # Every unique multiset has the same six positions, including repetitions.
    strata = Counter()
    for group in rows:
        if "".join(sorted(group)) != group or winner(group) is None:
            continue
        sweep = score(arrange([group]), modes=("price", "both"))
        price = sweep["methods"]["price"][0][0]
        both = sweep["methods"]["both"][0][0]
        require(2 <= price <= both <= 3 * price)
        strata[f"{price}->{both}"] += 1
    result["eligible_multisets_by_one_cart_hits_of_six"] = strata
    return result


def threshold():
    # No regulars or fees. An IID candidate is stale/short with probability d.
    # K=3 and exactness equal. Find the first basis point reaching a 10x HTTP ratio.
    base = 10000

    def counts(d):
        return (
            base**3 + 4 * (base**3 + d * base**2 + d * d * base),
            base**3 + 4 * (base**3 - d**3),
        )

    bound = next(d for d in range(base + 1) if counts(d)[0] >= 10 * counts(d)[1])
    return {
        "denominator": base,
        "first_10x": bound,
        "below": counts(bound - 1),
        "at": counts(bound),
    }


def study():
    complete = symmetric()
    profiles = {key: independent(key) for key in PROFILES}
    eq = profiles["equal"]
    for k in MODES:
        for uniform, all_six in zip(
            eq["methods"][k], complete["methods"][k], strict=True
        ):
            require([x * 6 for x in uniform] == all_six)
    # The synthetic 11-case arrangement is not IID. Don't call a uniform
    # posterior optimized on that panel or count any real screen observations.
    controls = tuple(k for k in MODES if k not in ("optimal", "combined"))
    return {
        "states": STATES,
        "weights": PROFILES,
        "columns": METRICS,
        "budgets": BUDGETS,
        "case_positions": score(arrange(CASES, [ORDERS[0]]), modes=controls),
        "case_positions_rotated": score(arrange(CASES), modes=controls),
        "all_orders": complete,
        "iid": profiles,
        "three_cart_http_threshold": threshold(),
    }


def render():
    return json.dumps(study(), sort_keys=True, indent=2) + "\n"


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--print", action="store_true", dest="emit")
    args = cli.parse_args()
    data = render()
    if args.emit:
        print(data, end="")
    else:
        require(data.encode() == REPORT.read_bytes())
        print("Bouquet policy replay matched.")


if __name__ == "__main__":
    main()
