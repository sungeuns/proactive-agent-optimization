"""Reassign tentative grants while preserving count and limiting the cost, before issuance."""

import heapq
from collections import Counter
from dataclasses import dataclass
from fractions import Fraction
from random import Random

from . import catch_renew_firstgrant_history_match as match

WIDTHS, need = match.widths, match.need
PLAN = match.records.ROOT / "research/catch-renew-firstgrant-history-swap-plan.ko.md"


@dataclass(frozen=True, slots=True)
class Scattered:
    rank: bytes
    cost: int
    items: tuple[int, ...]

    @property
    def width(self):
        return len(self.items)


def rewire(rows, prefix):
    """Degree-preserving stress test. A price is a fixed support request, not a new SKU sum."""
    rng = Random(prefix)
    slots = []
    boxes = []
    for i, r in enumerate(rows):
        boxes.append(list(r.items))
        slots.extend((i, j) for j in range(r.width))
    for _ in range(2 * len(slots)):
        a, i = rng.choice(slots)
        b, j = rng.choice(slots)
        first, second = boxes[a][i], boxes[b][j]
        if first not in boxes[b] and second not in boxes[a]:
            boxes[a][i], boxes[b][j] = second, first
    revised = [
        Scattered(r.rank, r.cost, tuple(sorted(k)))
        for r, k in zip(rows, boxes, strict=True)
    ]
    need(all(len(set(r.items)) == r.width for r in revised))
    need(
        Counter(j for r in revised for j in r.items)
        == Counter(j for r in rows for j in r.items)
    )
    return revised


def score(x, n):
    return sum((Fraction(x[w] ** 2, n[w]) for w in WIDTHS if n[w]), Fraction(0))


def exchange(rows, selected, budget, allow_slack):
    """Do not accept a switch unless it improves weighted variance in this cell."""
    allowed = set(rows)
    picks = set(selected)
    need(len(allowed) == len(rows))
    before = match.audit(selected, allowed, budget, 1)
    n = Counter(r.width for r in rows)
    x = Counter(r.width for r in picks)
    owners = {}
    groups = {w: [] for w in WIDTHS}

    def install(r):
        heapq.heappush(groups[r.width], (-r.cost, r.rank, r))
        for j in r.items:
            need(j not in owners)
            owners[j] = r

    for r in picks:
        install(r)
    slack = budget - before["face"]
    old = score(x, n)
    changes = 0
    review = sorted(
        allowed - picks,
        key=lambda r: (Fraction(x[r.width], n[r.width]), r.cost, r.rank),
    )
    for candidate in review:
        conflicts = {owners[j] for j in candidate.items if j in owners}
        if len(conflicts) > 1:
            continue
        if conflicts:
            options = list(conflicts)
        else:
            options = []
            for waiting in groups.values():
                while waiting and waiting[0][-1] not in picks:
                    heapq.heappop(waiting)
                if waiting:
                    options.append(waiting[0][-1])
        outgoing = None
        best = None
        b = candidate.width
        for r in options:
            a = r.width
            if a == b or r.cost + (slack if allow_slack else 0) < candidate.cost:
                continue
            if (2 * x[a] - 1) * n[b] <= (2 * x[b] + 1) * n[a]:
                continue
            key = (Fraction(2 * x[a] - 1, n[a]), r.cost, r.rank)
            if best is None or key > best:
                outgoing, best = r, key
        if outgoing is None:
            continue
        changes += 1
        picks.remove(outgoing)
        for i in outgoing.items:
            need(owners.pop(i) == outgoing)
        x[outgoing.width] -= 1
        x[b] += 1
        picks.add(candidate)
        install(candidate)
        slack += outgoing.cost - candidate.cost
        need(slack >= 0)
    final = score(x, n)
    need(final <= old and (changes == 0) == (final == old))
    out = match.audit(picks, allowed, budget, 1)
    need(out["awards"] == before["awards"] and out["face"] == budget - slack)
    if not allow_slack:
        need(out["face"] <= before["face"])
    out.update(
        {
            "trades": changes,
            "replaced": len(picks - set(selected)),
            "improvedCells": int(changes > 0),
        }
    )
    return out


def options(rows, selected, budget):
    return {
        "original": match.audit(selected, set(rows), budget, 1),
        "fixed": exchange(rows, selected, budget, False),
        "slack": exchange(rows, selected, budget, True),
    }


def experiments(batch, prefix, percent, scattered):
    b = batch.amount * percent // 100
    out = {}
    small = match.take(batch.small, b)
    optimal = batch.optimum.select(b)
    out["small"] = options(batch.arrivals, small, b)
    out["optimal"] = options(batch.arrivals, optimal, b)
    need(out["optimal"]["fixed"]["face"] == out["optimal"]["original"]["face"])
    if scattered:
        rows = rewire(batch.arrivals, prefix)
        small = sorted(rows, key=lambda r: r.cost)
        out["shuffled"] = {
            "moved": sum(
                tuple(r.items) != s.items
                for r, s in zip(batch.arrivals, rows, strict=True)
            ),
            "arrival": match.audit(match.take(rows, b), set(rows), b, 1),
            "balanced": match.audit(match.balance(small, b), set(rows), b, 1),
            "small": options(rows, match.take(small, b), b),
        }
    return out
