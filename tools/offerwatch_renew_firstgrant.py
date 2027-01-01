"""Plan a fixed support budget and two campaign quotas for existing cart requests."""

from math import lcm

from . import offerwatch_renew_firstcover_budget as cover

need, number = cover.need, cover.number
MAX = 100000
POLICIES = ("arrival", "cheapest", "maximum", "balanced")


def validate(budget, stockA, stockB, requests):
    number(budget, 10**15, 0)
    for cap in (stockA, stockB):
        number(cap, 10**9, 0)
    need(type(requests) is list and len(requests) <= MAX)
    for row in requests:
        need(type(row) is list and len(row) == 3)
        a, b, c = row
        need(number(a, 2, 0) + number(b, 2, 0) > 0)
        number(c, 10**9, 0)


def best(requests, ordered, budget, stockA, stockB):
    """For k admissions at least k-B must be A only, and k-A must be B only."""
    only_a = [i for i in ordered if not requests[i][1]]
    only_b = [i for i in ordered if not requests[i][0]]

    def select(k):
        a = max(0, k - stockB)
        b = max(0, k - stockA)
        if a > len(only_a) or b > len(only_b) or a + b > k:
            return None
        picked = set(only_a[:a] + only_b[:b])
        spend = sum(requests[i][2] for i in picked)
        if spend > budget:
            return None
        for i in ordered:
            if len(picked) == k:
                break
            if i not in picked:
                spend += requests[i][2]
                if spend > budget:
                    return None
                picked.add(i)
        return picked

    lo, hi = 0, min(stockA + stockB, len(requests))
    result = set()
    while lo < hi:
        k = (lo + hi + 1) // 2
        choice = select(k)
        if choice is None:
            hi = k - 1
        else:
            result = choice
            lo = k
    return sorted(result)


def balanced(rows, order, budget, stockA, stockB):
    """Maximize the minimum admitted fraction among represented basket types, then volume."""
    buckets = {}
    for i in order:
        buckets.setdefault(tuple(rows[i][:2]), []).append(i)
    unit = lcm(*(len(v) for v in buckets.values()))

    def allocation(target):
        a, b, c = stockA, stockB, budget
        required = set()
        for (u, v), members in buckets.items():
            count = (target * len(members) + unit - 1) // unit
            a -= u * count
            b -= v * count
            head = members[:count]
            c -= sum(rows[i][2] for i in head)
            if min(a, b, c) < 0:
                return None
            required.update(head)
        return required, a, b, c

    lo, hi = 0, unit
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if allocation(mid) is None:
            hi = mid - 1
        else:
            lo = mid
    must, a, b, c = allocation(lo)
    rest = [i for i in order if i not in must]
    return sorted(must.union(best(rows, rest, c, a, b)))


def plan(budget, stockA, stockB, requests, policy="maximum"):
    validate(budget, stockA, stockB, requests)
    need(policy in POLICIES)
    order = list(range(len(requests)))
    if policy != "arrival":
        order.sort(key=lambda i: requests[i][2])
    if policy == "balanced":
        return balanced(requests, order, budget, stockA, stockB)
    if policy == "maximum":
        return best(requests, order, budget, stockA, stockB)
    result = []
    for i in order:
        a, b, c = requests[i]
        if a <= stockA and b <= stockB and c <= budget:
            stockA -= a
            stockB -= b
            budget -= c
            result.append(i)
    return sorted(result)


def compare(doc):
    need(type(doc) is dict and set(doc) == {"budget", "stockA", "stockB", "requests"})
    rows = doc["requests"]
    result = {}
    for name in POLICIES:
        selected = plan(**doc, policy=name)
        a, b, c = (sum(rows[i][j] for i in selected) for j in range(3))
        result[name] = {
            "selected": selected,
            "count": len(selected),
            "amount": c,
            "budgetLeft": doc["budget"] - c,
            "leftA": doc["stockA"] - a,
            "leftB": doc["stockB"] - b,
        }
    return result
