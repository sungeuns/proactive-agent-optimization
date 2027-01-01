"""Exact opportunity counts for one alert per complete offer key. No customer data."""

import hashlib
import json
import sys
from collections import Counter
from fractions import Fraction
from functools import cache
from itertools import product
from math import comb
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / "research/catch-seen-bounds-plan.ko.md"
FILE = ROOT / "results/measured/catch-seen-bounds.json"
PLAN_HASH = "f9c8d0765cdfd555f470f019338333bf405e300fd319a02ddb3ad0db296327c1"
POLICIES = (
    "cheap",
    "early",
    "added",
    "rotate",
    "early_rotate",
    "seen",
    "seen_new",
    "seen_early_rotate",
    "seen_rotate",
    "attempted",
    "retry_definite",
)
# A cell is defined even if the policy chooses a different offer.
# OK and LOST both displayed. LOST and FAIL both return no receipt.
OK, FAIL, LOST, FALSE = "ok", "fail", "lost", "false"
NEGATIVE = "not_displayed"


def need(value):
    if not value:
        raise ValueError("Invalid display opportunity experiment")


def encode(obj):
    return json.dumps(
        obj, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()


def sparse(n, u, k, kept):
    """All n were attempted once. Of n-u actual displays, kept have reliable receipts."""
    need(all(type(x) is int for x in (n, u, k, kept)))
    need(n >= 1 and 0 < k <= n and 0 < u <= n and 0 <= kept <= n - u)
    unknown = n - kept
    tries = min(k, unknown)
    previous = n - u
    blind = Fraction(k * u, n)
    first = Fraction(tries * u, unknown)
    ceiling = min(k, u)
    return {
        "without_rank_info": blind,
        "first": first,
        "repeat_displays": tries - first,
        "repeat_checks": k - first,
        "chance_any": 1 - Fraction(comb(unknown - u, tries), comb(unknown, tries)),
        "marginal_ratio": first / blind,
        "cumulative_ratio": (previous + first) / (previous + blind),
        "ideal": ceiling,
        "known_failure_queue": ceiling,
    }


def sparse_table():
    rows = []
    for n, k in product((100, 1000), (1, 10, 100)):
        for u in sorted({1, 10, n // 10, n // 2, n}):
            for kept in sorted(
                {(n - u) * percent // 100 for percent in (0, 50, 90, 99, 100)}
            ):
                metrics = sparse(n, u, k, kept)
                rows.append(
                    {
                        "items": n,
                        "unshown": u,
                        "budget": k,
                        "kept": kept,
                        **{m: str(v) for m, v in metrics.items()},
                    }
                )
    return rows


class Offer(NamedTuple):
    sku: int
    start: int
    end: int
    unit: int
    fee: int = 0


def rank(candidates, policy, confirmed, last, previous):
    """The policy receives keys and device history only, never potential outcomes."""

    def key(item):
        old = item in previous
        recent = last.get(item, -1)
        done = item in confirmed
        price = (item.unit + item.fee, item.sku)
        early = (item.end, old, *price)
        if policy == "cheap":
            return price
        if policy == "early":
            return early
        if policy == "added":
            return old, *early
        if policy == "rotate":
            return recent, *early
        if policy == "early_rotate":
            return item.end, recent, *price
        if policy in ("seen", "attempted"):
            return done, *early
        if policy == "seen_new":
            return done, old, *early
        if policy in ("seen_early_rotate", "retry_definite"):
            return done, item.end, recent, *price
        if policy == "seen_rotate":
            return done, recent, *early
        raise ValueError(policy)

    return min(candidates, key=key)


def simulate(schedule, policy, restart="none", ledger="all"):
    """Every nonempty visit consumes one check. Suppress a known repeat after checking."""
    need(restart in ("none", "lost", "receipts") and ledger in ("all", "last"))
    need(policy in POLICIES)
    actual = set()
    confirmed = set()
    last = {}
    previous = set()
    measures = dict.fromkeys(
        ("checks", "repeat_checks", "failed", "duplicates", "held", "false_holds"), 0
    )
    for tick, cells in enumerate(schedule):
        if tick == 1 and restart != "none":
            previous = set()
            last.clear()
            if restart == "lost":
                confirmed.clear()
        available = set(cells)
        if available:
            item = rank(available, policy, confirmed, last, previous)
            need(item.start <= tick < item.end)
            last[item] = tick
            measures["checks"] += 1
            measures["repeat_checks"] += int(item in actual)
            if item in confirmed:
                measures["held"] += 1
                measures["false_holds"] += int(item not in actual)
            else:
                result = cells[item]
                need(result in (OK, FAIL, LOST, FALSE, NEGATIVE))
                if result in (OK, LOST):
                    measures["duplicates"] += int(item in actual)
                    actual.add(item)
                else:
                    measures["failed"] += 1
                if (
                    result in (OK, FALSE)
                    or policy == "attempted"
                    or (policy == "retry_definite" and result != NEGATIVE)
                ):
                    if ledger == "last":
                        confirmed = {o for o in confirmed if o.sku != item.sku}
                    confirmed.add(item)
        previous = available
    measures["first"] = len(actual)
    need(
        measures["checks"]
        == sum(measures[k] for k in ("held", "failed", "duplicates", "first"))
    )
    return measures


def optimum(schedule):
    """Maximum distinct eligible displays with full foresight, one check per visit."""
    states = {frozenset()}
    for cells in schedule:
        reachable = [key for key, value in cells.items() if value in (OK, LOST)]
        states |= {done | {key} for done in states for key in reachable}
    return max(map(len, states))


def windows(kind, n=3):
    need(kind in ("perfect", "shared", "individual"))
    need(n in (2, 3))
    intervals = [(a, b) for a in range(3) for b in range(a + 1, 4)]
    for spans in product(intervals, repeat=n):
        items = [Offer(i, a, b, 10 + i) for i, (a, b) in enumerate(spans)]
        cells = [
            (t, item) for t in range(3) for item in items if item.start <= t < item.end
        ]
        length = {"perfect": 0, "shared": 3, "individual": len(cells)}[kind]
        for bits in product((OK, FAIL), repeat=length):
            row = [{}, {}, {}]
            for i, (t, item) in enumerate(cells):
                row[t][item] = OK if not bits else bits[t if kind == "shared" else i]
            yield row


def receipts(extra=None):
    a, b = Offer(0, 0, 3, 10), Offer(1, 0, 3, 11)
    need(extra in (None, FALSE, NEGATIVE))
    states = (OK, FAIL, LOST, extra) if extra else (OK, FAIL, LOST)
    for bits in product(states, repeat=6):
        yield [{a: bits[i], b: bits[i + 1]} for i in (0, 2, 4)]


def aggregate(schedules, restart="none"):
    n = bound = 0
    scores = {p: Counter() for p in POLICIES}
    for schedule in schedules:
        n += 1
        top = optimum(schedule)
        bound += top
        results = {p: simulate(schedule, p, restart) for p in POLICIES}
        for name, metrics in results.items():
            s = scores[name]
            s.update(metrics)
            diff = metrics["first"] - results["seen"]["first"]
            regret = top - metrics["first"]
            need(regret >= 0 and metrics["checks"] == results["seen"]["checks"])
            s.update(
                wins=diff > 0, losses=diff < 0, at_bound=regret == 0, shortfall=regret
            )
    return {"cases": n, "bound": bound, "policies": scores}


def best_utility(cost):
    """Causal upper bound for two persistent offers, OK, FAIL and LOST equiprobable."""
    need(cost >= 0)

    @cache
    def value(remaining, pending):
        if not remaining:
            return Fraction(0)
        # A free hold models suppressing an uncertain attempt, even after checking.
        best = value(remaining - 1, pending)
        for j, unanswered in enumerate(pending):
            if unanswered < 0:
                continue
            fresh = Fraction(1, 2**unanswered)
            reward = Fraction(2, 3) * (fresh - cost * (1 - fresh))

            def future(state, index=j):
                return value(
                    remaining - 1, pending[:index] + (state,) + pending[index + 1 :]
                )

            best = max(best, reward + (future(-1) + 2 * future(unanswered + 1)) / 3)
        return best

    return value(3, (0, 0))


def utility(reference):
    need(reference["cases"] == 729)
    result = {}
    for cost in (0, Fraction(1, 2), 1, 2):
        bound = best_utility(cost)
        achieved = {
            name: Fraction(r["first"] - cost * r["duplicates"], 729)
            for name, r in reference["policies"].items()
        }
        need(max(achieved.values()) <= bound)
        result[str(cost)] = {
            "optimal": str(bound),
            "policies": {m: str(v) for m, v in achieved.items()},
        }
    return result


def examples():
    a = Offer(0, 0, 3, 10)
    b = Offer(1, 0, 3, 11)
    changed = a._replace(fee=2)
    closing = Offer(0, 0, 2, 10)
    new = Offer(1, 1, 3, 11)
    policies = {
        "sticky_failure": [{a: FAIL, b: OK}] * 3,
        "earlier_failed": [{closing: FAIL}, {closing: OK, new: OK}, {new: OK}],
        "confirmation_lost": [{a: LOST, b: OK}, {a: OK, b: OK}, {a: OK, b: OK}],
        "false_confirmation": [{a: FALSE, b: FAIL}, {a: OK, b: FAIL}, {a: OK, b: FAIL}],
    }
    results = {
        k: {p: simulate(schedule, p) for p in POLICIES}
        for k, schedule in policies.items()
    }
    cycle = [{a: OK}, {changed: OK}, {a: OK}]
    results["fee_cycle"] = {
        k: simulate(cycle, "seen", ledger=k) for k in ("all", "last")
    }
    return results


def run():
    need(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_HASH)
    normal = aggregate(receipts())
    return {
        "plan": PLAN_HASH,
        "sparse": sparse_table(),
        "windows": {
            k: aggregate(windows(k)) for k in ("perfect", "shared", "individual")
        },
        "two_items": {
            k: aggregate(windows(k, 2)) for k in ("perfect", "shared", "individual")
        },
        "receipts": {
            "none": normal,
            "lost": aggregate(receipts(), "lost"),
            "receipts": aggregate(receipts(), "receipts"),
            "corrupt": aggregate(receipts(FALSE)),
            "definite": aggregate(receipts(NEGATIVE)),
        },
        "utility": utility(normal),
        "examples": examples(),
    }


def verify(saved):
    need(encode(saved) == encode(run()))


if __name__ == "__main__":
    need(sys.argv[1:] in ([], ["--write"]))
    if sys.argv[1:]:
        record = encode(run()) + b"\n"
        with FILE.open("xb") as out:
            out.write(record)
    verify(json.loads(FILE.read_bytes()))
    print("Verified first-display information bounds and small scheduling experiments.")
