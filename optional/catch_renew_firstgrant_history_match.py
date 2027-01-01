"""Synthetic support windows on a common enrollment roster. No raw product IDs."""

from bisect import bisect_right
from collections import Counter
from dataclasses import dataclass
from hashlib import sha256
from itertools import chain

from . import catch_renew_firstgrant_history_source as records

need, widths, limit = records.need, records.WIDTHS, records.FEE
GREEDY = ("arrival", "reverse", "small", "pressure", "byWidth", "finish")
METHODS = (*GREEDY, "optimal")
RATES = (10, 25, 50, 100)


@dataclass(frozen=True, slots=True)
class Request:
    start: int
    end: int
    cost: int
    rank: bytes

    def __post_init__(self):
        need(type(self.start) is int and 0 <= self.start)
        need(type(self.end) is int and self.width in widths)
        need(type(self.cost) is int and 1 <= self.cost <= limit)
        need(type(self.rank) is bytes)

    @property
    def width(self):
        return self.end - self.start

    @property
    def items(self):
        return range(self.start, self.end)


def request(prefix, start, width, amount):
    token = f"{prefix}/{start}/{width}".encode()
    return Request(start, start + width, amount, sha256(token).digest())


class Optimum:
    """Least face cost by count in end-sorted prefixes with one unit per position."""

    def __init__(self, choices):
        self.order = sorted(choices, key=lambda r: (r.end, r.rank))
        ends = [x.end for x in self.order]
        self.parents = []
        self.table = [[0]]
        for candidate in self.order:
            parent = bisect_right(ends, candidate.start)
            self.parents.append(parent)
            skip = self.table[-1]
            earlier = self.table[parent]
            take = candidate.cost
            row = skip.copy()
            for j, cost in enumerate(earlier, 1):
                if j == len(row):
                    row.append(cost + take)
                elif cost + take < row[j]:
                    row[j] = cost + take
            self.table.append(row)

    def select(self, budget):
        need(type(budget) is int and budget >= 0)
        goal = bisect_right(self.table[-1], budget) - 1
        k = goal
        j = len(self.order)
        result = []
        while k:
            skip = self.table[j - 1]
            if k >= len(skip) or self.table[j][k] < skip[k]:
                result.append(self.order[j - 1])
                j = self.parents[j - 1]
                k -= 1
            else:
                j -= 1
        need(sum(r.cost for r in result) == self.table[-1][goal])
        return result


def take(order, budget, stock=1):
    """A request needs one whole coupon and all its SKUs at the same time."""
    left = budget
    usage = {}
    picked = []
    for r in order:
        if r.cost <= left and all(usage.get(j, 0) < stock for j in r.items):
            left -= r.cost
            picked.append(r)
            for j in r.items:
                usage[j] = usage.get(j, 0) + 1
        if left == 0:
            break
    return picked


def balance(small, budget, stock=1):
    """Prioritize lowest served fraction. Within a width offer the cheapest feasible request."""
    queues = {w: [] for w in widths}
    for r in reversed(small):
        queues[r.width].append(r)
    sizes = {w: len(v) for w, v in queues.items()}
    granted = dict.fromkeys(widths, 0)
    picked = []
    usage = {}
    while budget:
        available = []
        for w, q in queues.items():
            while (
                q
                and q[-1].cost <= budget
                and any(usage.get(i, 0) >= stock for i in q[-1].items)
            ):
                q.pop()
            if q and q[-1].cost <= budget:
                available.append((granted[w] / sizes[w], q[-1].cost, q[-1].rank, w))
        if not available:
            break
        w = min(available)[-1]
        r = queues[w].pop()
        picked.append(r)
        granted[w] += 1
        budget -= r.cost
        for j in r.items:
            usage[j] = usage.get(j, 0) + 1
    return picked


def audit(picks, allowed, budget, stock):
    need(len(picks) == len(set(picks)) and all(r in allowed for r in picks))
    counts = Counter(chain.from_iterable(x.items for x in picks))
    need(max(counts.values(), default=0) <= stock)
    spent = sum(r.cost for r in picks)
    need(spent <= budget)
    count = Counter(r.width for r in picks)
    return {
        "awards": len(picks),
        "face": spent,
        "units": sum(counts.values()),
        "widths": [count[w] for w in widths],
    }


class Batch:
    def __init__(self, rows):
        self.allowed = set(rows)
        need(len(self.allowed) == len(rows) == len({r.rank for r in rows}))
        self.requests = len(rows)
        self.amount = sum(r.cost for r in rows)
        self.composition = Counter(x.width for x in rows)
        self.pressure = Counter(chain.from_iterable(r.items for r in rows))
        self.arrivals = sorted(rows, key=lambda r: r.rank)
        self.small = sorted(self.arrivals, key=lambda r: r.cost)
        self.finish = sorted(self.arrivals, key=lambda r: r.end)
        # Count different contested positions for each competing item request, including repeats across SKUs.
        self.order = {
            "arrival": self.arrivals,
            "reverse": self.arrivals[::-1],
            "small": self.small,
            "pressure": sorted(
                self.small,
                key=lambda r: r.cost * (1 + sum(self.pressure[j] - 1 for j in r.items)),
            ),
            "finish": self.finish,
        }
        self.unlimited_stock = []
        total = 0
        for r in self.small:
            total += r.cost
            self.unlimited_stock.append(total)
        self.unlimited_budget = len(take(self.finish, self.amount, 1))
        self.optimum = None

    def info(self, budget, stock):
        contenders = sum(
            any(self.pressure[j] > stock for j in r.items) for r in self.arrivals
        )
        return {
            "cells": 1,
            "populated": int(self.requests > 0),
            "requests": self.requests,
            "contenders": contenders,
            "distinct": len(self.pressure),
            "contested": sum(n > stock for n in self.pressure.values()),
            "face": self.amount,
            "budget": budget,
            "approvalIfNoStockLimit": bisect_right(self.unlimited_stock, budget),
            "widths": [self.composition[k] for k in widths],
        }

    def select(self, budget, stock=1, exact=True):
        need(type(budget) is int and budget >= 0)
        need(type(stock) is int and stock >= 1)
        rows = {name: take(order, budget, stock) for name, order in self.order.items()}
        rows["byWidth"] = balance(self.small, budget, stock)
        if exact:
            need(stock == 1)
            if self.optimum is None:
                self.optimum = Optimum(self.finish)
            rows["optimal"] = self.optimum.select(budget)
        info = self.info(budget, stock)
        reports = {}
        for key, picked in rows.items():
            out = audit(picked, self.allowed, budget, stock)
            n = len(picked)
            need(n <= info["approvalIfNoStockLimit"])
            out["aboveSmall"] = int(n > len(rows["small"]))
            out["belowSmall"] = int(n < len(rows["small"]))
            out["aboveArrival"] = int(n > len(rows["arrival"]))
            out["belowArrival"] = int(n < len(rows["arrival"]))
            if exact:
                best = rows["optimal"]
                need(n <= len(best) <= self.unlimited_budget)
                if budget >= self.amount:
                    need(len(best) == self.unlimited_budget)
                if n == len(best):
                    need(out["face"] >= sum(r.cost for r in best))
                out["belowOptimum"] = int(n < len(best))
            reports[key] = out
        if exact:
            info["approvalIfNoBudgetLimit"] = self.unlimited_budget
        return {"input": info, "methods": reports}


def score(cell, prefix):
    """Only the first rule determines the matched-budget contrasts."""
    amounts = {}
    for i, name in enumerate(records.RULES):
        amounts[name] = [
            request(prefix, start, width, prices[i])
            for start, width, *prices in cell
            if prices[i]
        ]
    full = Batch(amounts["after"])
    ratios = {str(p): full.select(full.amount * p // 100) for p in RATES}
    cap = full.amount // 4
    return full, {
        "percent": ratios,
        "two": full.select(cap, stock=2, exact=False),
        "common": {
            name: Batch(price).select(cap)
            for name, price in amounts.items()
            if name != "after"
        },
    }
