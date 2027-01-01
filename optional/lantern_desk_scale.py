"""Optimistic HTTP bounds per independent price change. No personal state is pooled."""

from . import lantern_desk as desk
from . import lantern_desk_history as history
from . import lantern_wave as wave


def count(n, carts, opened, *, registration=True):
    """Return individual and best coalesced counts with the same private work."""
    if (
        not all(type(v) is int for v in (n, carts, opened))
        or not (0 <= opened <= carts <= n and n > 0)
        or type(registration) is not bool
    ):
        raise ValueError("Invalid cohort")
    individual = 3 * carts + opened
    return 2 * n + individual, (2 if registration else 1 + n) + individual


def minimum(factor, carts, opened, *, stages=2):
    """Simultaneous requests in both stages. All fixed private work is retained."""
    if (
        type(stages) is not int
        or stages not in (1, 2)
        or type(factor) is not int
        or factor < 1
    ):
        raise ValueError("Invalid factor")
    count(max(carts, 1), carts, opened)
    return max(
        carts, factor + ((factor - 1) * (3 * carts + opened) + stages - 1) // stages
    )


def totals(sizes, threshold, k, *, registration=True):
    """A fixed number of candidates per group, or None when everyone qualifies."""
    groups = people = alone = combined = 0
    for size, freq in sizes.items():
        n = int(size)
        if n < threshold:
            continue
        qualified = n if k is None else min(n, k)
        a, b = count(n, qualified, qualified, registration=registration)
        groups += freq
        people += n * freq
        alone += freq * a
        combined += freq * b
    return groups, people, alone, combined


def opens_budget(people, groups, candidates, factor):
    """Maximum reopens in an aggregate cohort at a target ratio. None if infeasible."""
    if (
        not all(type(v) is int for v in (people, groups, candidates, factor))
        or not 0 < groups <= people
        or not 0 <= candidates <= people
        or factor <= 1
    ):
        raise ValueError("Invalid group")
    budget = (2 * people - 2 * factor * groups) // (factor - 1) - 3 * candidates
    return min(candidates, budget) if budget >= 0 else None


def evidence():
    for row in wave.check(wave.load()):
        k = row[1]["carts"]
        wave.require(
            (row[1]["http"], row[100]["http"]) == count(100, k, 0), "Public reads"
        )
    rows = desk.check(desk.load())
    for label, row in rows.items():
        wave.require(row["fresh"]["reads"] == int(label != "withdrawn"), "Return reads")
    return history.load()


def main():
    doc = evidence()
    for skip in ((), ("nov",)):
        sizes = history.combine(doc, exclude=skip)["sizes"]["now"]
        for limit in (1, 50, 100):
            for k, reg in ((0, True), (1, True), (6, True), (None, True), (1, False)):
                groups, n, a, b = totals(sizes, limit, k, registration=reg)
                print(
                    skip, limit, k, reg, groups, n, a, b, round(a / b, 3) if b else None
                )
    groups, n, _, _ = totals(history.combine(doc)["sizes"]["now"], 50, 6)
    print("threshold, 50+ cohort", opens_budget(n, groups, 6 * groups, 10))
    for k in (1, 6):
        print(
            "on change only",
            k,
            [minimum(target, k, k, stages=1) for target in (10, 100)],
        )
        print("min N", k, [minimum(target, k, k) for target in (10, 100)])


if __name__ == "__main__":
    main()
