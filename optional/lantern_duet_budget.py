"""Exact policy search on the four synthetic rule sets, using measured cart outcomes."""

from functools import cache
from itertools import permutations, product

from . import lantern_duet as d

NAME = "results/lantern-duet-budget.json"
PLAN = "research/lantern-duet-budget-plan.ko.md"
VIEWS = ("brief", "scope", "limit", "full")
RULES = d.exp.RULES


def matrix(doc):
    d.check(doc)
    table = {}
    for group in doc["grid"]:
        rule = group["offer"]["scope"], group["offer"]["limit"]
        for bill in group["bills"]:
            counts = {line[1]: line[2] for line in bill["before"]["lines"]}
            key = rule, (counts.get("TEA-51", 0), counts.get("TEA-52", 0))
            d.require(key not in table, "Duplicate observation")
            table[key] = None if bill["after"] is None else bill["after"]["totals"][3]
    d.require(len(table) == 56, "Incomplete matrix")
    return table


def groups(view):
    d.require(view in VIEWS, "Wrong public projection")
    bins = {}
    for i, (scope, limit) in enumerate(RULES):
        key = (
            scope if view in ("scope", "full") else None,
            limit if view in ("limit", "full") else None,
        )
        bins.setdefault(key, []).append(i)
    return tuple(tuple(b) for b in bins.values())


def lists(n):
    options = [(x, n - x) for x in range(n + 1)]
    limits = (n * 99200,) if n == 2 else (n * 99200, n * 104200 - 10000)
    for k in range(1, 4):
        for order in permutations(options, k):
            for caps in product(limits, repeat=k):
                yield tuple(zip(order, caps, strict=True))


def solve(table, options):
    prices = tuple(
        tuple(table[rule, counts] for counts, _ in options) for rule in RULES
    )
    winners = tuple(
        next(
            (
                j
                for j, (_, cap) in enumerate(options)
                if line[j] is not None and line[j] <= cap
            ),
            None,
        )
        for line in prices
    )

    @cache
    def best(rules, paid, left):
        # The solver can only distinguish worlds with different published facts
        # or observations. Even a known winner requires its own verified bill.
        first = {winners[r] for r in rules}
        if len(first) == 1 and next(iter(first)) in paid:
            return len(rules), 0, None
        if not left or first == {None}:
            return 0, 0, None
        top = 0, 0, None
        for j in range(len(options)):
            if j in paid:
                continue
            blocks = {}
            for r in rules:
                blocks.setdefault(prices[r][j], []).append(r)
            hits, calls = 0, len(rules)
            for sub in blocks.values():
                a, b, _ = best(tuple(sub), paid | {j}, left - 1)
                hits += a
                calls += b
            if (hits, -calls) > (top[0], -top[1]):
                top = hits, calls, j
        return top

    result = {}
    for view in VIEWS:
        out = []
        for budget in (1, 2, 3):
            counts = [best(rules, frozenset(), budget) for rules in groups(view)]
            out.append([sum(v[0] for v in counts), sum(v[1] for v in counts)])
        result[view] = out
    return {
        "eligible": sum(v is not None for v in winners),
        "policies": result,
        "first_brief": best(tuple(range(4)), frozenset(), 1)[2],
    }


def totals(table, orders):
    masks = {k: [[0, 0] for _ in range(3)] for k in VIEWS}
    possible = n = 0
    for options in orders:
        n += len(RULES)
        row = solve(table, options)
        possible += row["eligible"]
        for k, series in row["policies"].items():
            for (success, cost), b in zip(series, masks[k], strict=True):
                b[0] += success
                b[1] += cost
    return {"cases": n, "eligible": possible, "policies": masks}


def gather():
    table = matrix(d.load())
    orders = {
        k: tuple((b.counts, b.ceiling) for b in d.exp.choices(k))
        for k in ("pair", "triple", "cap", "both")
    }
    return {
        "method": "simulation",
        "sources": {
            k: d.e.sha(k) for k in (PLAN, d.NAME, "optional/lantern_duet_budget.py")
        },
        "main": totals(table, orders.values()),
        "detail": {k: solve(table, v) for k, v in orders.items()},
        "expanded": {str(n): totals(table, lists(n)) for n in (2, 3, 4)},
    }


def main():
    result = gather()
    d.require(
        d.lab.h.lab.canonical(result) == (d.lab.ROOT / NAME).read_bytes(), "Drift"
    )
    print("main", result["main"])
    for size, row in result["expanded"].items():
        print(size, row)


if __name__ == "__main__":
    main()
