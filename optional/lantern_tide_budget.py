"""Counterfactual replay. Only the per-item bills come from the isolated store."""

from itertools import permutations, product

from . import lantern_tide as t

NAME = "results/lantern-tide-budget.json"
PLAN = "research/lantern-tide-budget-plan.ko.md"
METHODS = ("ranked", "possible", "infer", "known")
ITEMS = (51, 52, 53, 54)
PRICES = (104200, 110001)
TIMES = (True, False)
CAPS = (105000, 120000)
INTENTS = ("save", "coupon")
ORDERS = tuple(seq for size in (2, 3, 4) for seq in permutations(ITEMS, size))


def ledger(doc):
    """All 16 combinations must have a measured oracle. Never fill missing cells."""
    bills = {}
    ids = {}
    for n, row in enumerate(doc["rows"][:16], 1):
        if row["country"] != "JP":
            continue
        early = row["basis"]
        audit = row["after"]
        t.require(
            audit["zones"]["JP"]
            == {"fee": 15000, "minimum": 100000, "before_coupon": early}
            and audit["discount"] == 10000,
            "Not the same service",
        )
        price = audit["items"][1][2]
        for result in row["truth"]:
            i = int(result["sku"].split("-")[1])
            key = price, early, i
            charge = result["amounts"]
            t.require(
                charge and charge[1] == 10000 and result["before"][0] == charge[0],
                "Missing coupon",
            )
            bill = result["before"][3], charge[3]
            t.require(bills.setdefault(key, bill) == bill, "Conflicting observations")
            ids.setdefault(key, []).append(n)
    t.require(set(bills) == set(product(PRICES, TIMES, ITEMS)), "Incomplete crossing")
    return bills, [
        {
            "price": price,
            "before_coupon": early,
            "sku": i,
            "totals": list(bills[price, early, i]),
            "cases": ids[price, early, i],
        }
        for price, early, i in sorted(ids)
    ]


def forecast(price, early, i):
    unit = price if i == 51 else t.PRICES[i]
    return unit + 15000 * (unit < 100000), unit - 10000 + 15000 * (
        (unit if early else unit - 10000) < 100000
    )


def allowed(totals, cap, intent):
    a, b = totals
    return b <= cap and (intent == "coupon" or b < a)


def trace(seq, price, cap, intent, method, *, known, read):
    """A lookup is paid even when it only reveals which rule applies."""
    t.require(
        method in METHODS
        and ((type(known) is bool) if method == "known" else known is None),
        "Information leak",
    )
    possible = {known} if method == "known" else set(TIMES)
    calls = []
    for i in seq:
        estimates = {early: forecast(price, early, i) for early in possible}
        if method != "ranked" and not any(
            allowed(v, cap, intent) for v in estimates.values()
        ):
            continue
        actual = read(i)
        calls.append(i)
        consistent = {k for k, v in estimates.items() if v == actual}
        t.require(consistent, "Mixed rules or unsupported bill")
        if allowed(actual, cap, intent):
            return tuple(calls), i
        if method == "infer":
            possible = consistent
    return tuple(calls), None


def replay(doc):
    t.check(doc)
    bills, observations = ledger(doc)
    results = {
        m: [
            {
                "budget": b,
                "correct": 0,
                "wrong": 0,
                "missed": 0,
                "calls": 0,
                "unavailable_calls": 0,
            }
            for b in range(1, 5)
        ]
        for m in METHODS
    }
    mixed = unavailable = conflict = 0
    slices = {}
    for seq, price, cap, intent in product(ORDERS, PRICES, CAPS, INTENTS):
        winners = []
        for early in TIMES:

            def read(i, price=price, early=early):
                return bills[price, early, i]

            best = next((i for i in seq if allowed(read(i), cap, intent)), None)
            winners.append(best)
            unavailable += best is None
            name = f"{intent}-{cap}-" + ("before" if early else "after")
            group = slices.setdefault(
                name, {"cases": 0, "eligible": 0, "possible_one": 0, "known_one": 0}
            )
            group["cases"] += 1
            group["eligible"] += best is not None
            for method in METHODS:
                calls, chosen = trace(
                    seq,
                    price,
                    cap,
                    intent,
                    method,
                    known=early if method == "known" else None,
                    read=read,
                )
                t.require(chosen == best, "Unexpected choice")
                if method in ("known", "possible"):
                    group[method + "_one"] += chosen is not None and len(calls) == 1
                for r in results[method]:
                    limit = r["budget"]
                    used = min(limit, len(calls))
                    outcome = chosen if len(calls) <= limit else None
                    r["calls"] += used
                    r["unavailable_calls"] += used if best is None else 0
                    r["correct"] += best is not None and outcome == best
                    r["wrong"] += outcome is not None and outcome != best
                    r["missed"] += best is not None and outcome is None
        if winners[0] != winners[1]:
            if None in winners:
                mixed += 1
            else:
                conflict += 1
    count = sum(v["cases"] for v in slices.values())
    # For each pair with different non-null correct items, a deterministic
    # reader with one paid verification must miss at least one item.
    ceiling = count - unavailable - conflict
    t.require(results["possible"][0]["correct"] <= ceiling, "Unexpected information")
    return {
        "kind": "simulation",
        "sources": {
            n: t.e.sha(n) for n in (PLAN, "optional/lantern_tide_budget.py", t.NAME)
        },
        "observations": observations,
        "cases": count,
        "unavailable": unavailable,
        "conflict_pairs": conflict,
        "mixed_pairs": mixed,
        "one_cart_upper": ceiling,
        "groups": slices,
        "policies": results,
    }


def main():
    output = replay(t.load())
    t.require(
        (t.lab.ROOT / NAME).read_bytes() == t.lab.h.lab.canonical(output),
        "Counterfactual drift",
    )
    print(
        output["cases"],
        "cases",
        output["unavailable"],
        "ineligible",
        output["conflict_pairs"],
        "conflicts",
    )
    for key, rows in output["policies"].items():
        print(key, [(x["budget"], x["correct"], x["calls"], x["wrong"]) for x in rows])


if __name__ == "__main__":
    main()
