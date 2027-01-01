"""Post-hoc search-cost sensitivity under missing public corrections. No I/O to any shop."""

import argparse
import json
from itertools import combinations, permutations
from pathlib import Path

from .resend_panel import PLAN, channel, rows

OUT = Path(__file__).resolve().parents[1] / "results/resend-budget.json"
INITIAL = rows("add")[0]
AMOUNTS = tuple(c["amount"] for c in INITIAL)
INDICES = tuple(range(len(AMOUNTS)))
BY_AMOUNT = tuple(sorted(INDICES, key=AMOUNTS.__getitem__, reverse=True))
BASE = 110000
LIMIT = 100000
DELIVERY = 15000
MODES = ("latest", "initial", "all", "order", "discount", "previous_first")
GOALS = ("any", "cheapest")


def validate_panel():
    if len(INDICES) != 12 or len(set(AMOUNTS)) != 12:
        raise ValueError("Expected 12 distinct discounts")
    for i, c in enumerate(INITIAL):
        if c != {
            "code": f"perk{i + 1:02d}",
            "kind": "fixed_cart",
            "amount": AMOUNTS[i],
            "sku": "LAMP",
            "free": False,
            "minimum": 0,
        }:
            raise ValueError("Unexpected coupon")
        if not BASE - AMOUNTS[i] < LIMIT < BASE - AMOUNTS[i] + DELIVERY:
            raise ValueError("Only the delivery flag should determine eligibility")


def groups():
    # Hold the 20 core cases fixed, forcing *all* correction paths to be stale.
    main = []
    for kind, _route in PLAN[:20]:
        before, after = rows(kind)
        pair = []
        for offers in (before, after):
            if [offer | {"free": False} for offer in offers] != INITIAL:
                raise ValueError("Expected amount-preserving updates")
            pair.append(tuple(i for i, c in enumerate(offers) if c["free"]))
        main.append(tuple(pair))
    # All 79 distinct final sets, with a common uninformative first message.
    rolled = {
        key: [((), state) for state in combinations(INDICES, k)]
        for k, key in enumerate(("none", "single", "pair"))
    }
    return {
        "primary_forced_stale": main,
        **rolled,
        "pooled": [case for group in rolled.values() for case in group],
        "swap": [((i,), (j,)) for i, j in permutations(INDICES, 2)],
        "better": [((j,), (i, j)) for i, j in combinations(BY_AMOUNT, 2)],
    }


def order(mode, old, current):
    if mode == "latest":
        return [i for i in BY_AMOUNT if i in current][:1]
    if mode == "initial":
        return [i for i in BY_AMOUNT if i in old][:1]
    if mode == "discount":
        return BY_AMOUNT
    if mode == "previous_first":
        return sorted(BY_AMOUNT, key=lambda i: i not in old)
    if mode in ("all", "order"):
        return INDICES
    raise ValueError("Unknown policy")


def search(old, current, mode, goal, cap):
    # Only the corrected reference has access to 'current' before a query.
    if goal not in GOALS or type(cap) is not int or not 1 <= cap <= len(INDICES):
        raise ValueError("Invalid query contract")
    sequence = order(mode, old, current if mode == "latest" else ())
    used = 0
    best = None
    for i in sequence:
        if used == cap:
            break
        # Fixed discounts, nonnegative delivery: even a future free quote
        # cannot beat the price minus its advertised discount.
        if mode != "all" and best is not None and BASE - AMOUNTS[i] >= best:
            continue
        used += 1
        quote = BASE - AMOUNTS[i] + (0 if i in current else DELIVERY)
        if quote <= LIMIT and (best is None or quote < best):
            best = quote
            if mode != "all" and goal == "any":
                break
    return used, best


def summarize(cases, mode, goal, cap, merged=False):
    checks = []
    eligible = []
    missed = not_min = 0
    for index, (old, current) in enumerate(cases):
        policy = mode
        if merged:
            # All core messages have at most two revisions. No peeking at
            # unobserved state when the inbox and page both remain at v1.
            messages, page = channel(PLAN[index])
            if max([1, page, *messages]) == 2:
                policy = "latest"
        cost, chosen = search(old, current, policy, goal, cap)
        checks.append(cost)
        if current:
            eligible.append(cost)
            missed += chosen is None
            not_min += chosen != BASE - max(AMOUNTS[i] for i in current)
        elif chosen is not None:
            raise ValueError("No eligible cart")
    return {
        "checks": sum(checks),
        "average": round(sum(checks) / len(checks), 4),
        "worst": max(checks),
        "eligible_checks": sum(eligible),
        "eligible_average": round(sum(eligible) / len(eligible), 4)
        if eligible
        else None,
        "eligible_worst": max(eligible, default=None),
        "missed_any": missed,
        "missed_cheapest": not_min,
    }


def build():
    validate_panel()
    result = {}
    for name, cases in groups().items():
        methods = {}
        for mode in MODES:
            if mode in ("latest", "initial", "all"):
                methods[mode] = summarize(cases, mode, "cheapest", 12)
            else:
                for goal in GOALS:
                    for cap in (1, 2, 12):
                        methods[f"{mode}_{goal}_{cap}"] = summarize(
                            cases, mode, goal, cap
                        )
        if name == "primary_forced_stale":
            routes = {}
            for mode in ("initial", "order", "discount"):
                for cap in (1,) if mode == "initial" else (1, 2, 12):
                    routes[f"v2_else_{mode}_{cap}"] = summarize(
                        cases, mode, "any", cap, merged=True
                    )
            result["primary_scheduled"] = {
                "n": len(cases),
                "eligible": sum(bool(c[1]) for c in cases),
                "methods": routes,
            }
        result[name] = {
            "n": len(cases),
            "eligible": sum(bool(c[1]) for c in cases),
            "methods": methods,
        }
    return {
        "discounts": list(AMOUNTS),
        "discount_order": [i + 1 for i in BY_AMOUNT],
        "price": BASE,
        "shipping": DELIVERY,
        "ceiling": LIMIT,
        "panels": result,
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--record", action="store_true")
    args = cli.parse_args()
    data = build()
    payload = json.dumps(data, sort_keys=True, separators=(",", ":")) + "\n"
    if args.record:
        with OUT.open("x") as f:
            f.write(payload)
    elif OUT.read_text() != payload:
        raise ValueError("Changed search results")
    for name, panel in data["panels"].items():
        print(name, panel["eligible"], "eligible of", panel["n"])
        for key, row in panel["methods"].items():
            print(
                key,
                row["checks"],
                row["average"],
                row["worst"],
                row["missed_any"],
                row["missed_cheapest"],
            )
