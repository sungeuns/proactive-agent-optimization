"""Bounded, budget-independent price history for one complete ordered shop."""

import heapq
from collections import deque

from . import lantern_latch_pulse as p

UNKNOWN = -1
LIMITS = (2, 4, 8, 32)
POLICIES = ("fixed", "shared", "oldest")
need = p.need


class Book:
    """Per-item strict suffix maxima. Evict only after seeing the whole round."""

    def __init__(self, width, slots, policy="shared"):
        need(type(width) is int and 1 <= width <= 2000)
        need(type(slots) is int and slots in LIMITS and policy in POLICIES)
        self.slots = slots
        self.policy = policy
        self.width = width
        self.seq = 0
        self.cut = [0] * width
        self.pairs = [deque() for _ in range(width)]

    def push(self, values):
        need(type(values) in (list, tuple) and len(values) == self.width)
        for v in values:
            p.f.positive(v)
        p.f.positive(self.seq + 1)
        self.seq += 1
        for row, price in zip(self.pairs, values, strict=True):
            while row and row[-1][0] <= price:
                row.pop()
            row.append((price, self.seq))
        if self.policy == "fixed":
            for i, row in enumerate(self.pairs):
                if len(row) > self.slots:
                    self._evict(i)
            return
        excess = sum(map(len, self.pairs)) - self.width * self.slots
        if excess <= 0:
            return
        # A product may borrow space, but must give back borrowed records
        # before any protected one can be affected. Index breaks time ties.
        reserve = self.slots if self.policy == "shared" else 1
        queue = [
            (row[0][1], i) for i, row in enumerate(self.pairs) if len(row) > reserve
        ]
        heapq.heapify(queue)
        for _ in range(excess):
            _, i = heapq.heappop(queue)
            self._evict(i)
            row = self.pairs[i]
            if len(row) > reserve:
                heapq.heappush(queue, (row[0][1], i))

    def _evict(self, index):
        _, self.cut[index] = self.pairs[index].popleft()

    def query(self, index, cap, anchor):
        """Exact start, no new start (None), or not enough retained evidence."""
        need(type(index) is int and 0 <= index < self.width)
        need(type(anchor) is int and 1 <= anchor <= self.seq)
        p.f.positive(cap)
        row = self.pairs[index]
        if row[-1][0] > cap:
            return None
        for price, at in reversed(row):
            if at < anchor:
                break
            if price > cap:
                return at + 1
        return UNKNOWN if self.cut[index] >= anchor else None

    def records(self):
        need(self.seq > 0)
        return [[cut, list(row)] for cut, row in zip(self.cut, self.pairs, strict=True)]

    @classmethod
    def restore(cls, seq, slots, policy, records, prices):
        p.f.positive(seq)
        need(type(records) is list and len(records) == len(prices))
        book = cls(len(prices), slots, policy)
        book.seq = seq
        capacity = book.width * slots
        for i, record in enumerate(records):
            need(type(record) is list and len(record) == 2)
            cut, entries = record
            need(type(cut) is int and 0 <= cut < seq)
            need(type(entries) is list and 1 <= len(entries) <= capacity)
            need(policy != "fixed" or len(entries) <= slots)
            book.cut[i] = last = cut
            previous = 10**12
            for pair in entries:
                need(type(pair) is list and len(pair) == 2)
                price, t = pair
                p.f.positive(price)
                need(type(t) is int and last < t <= seq and price < previous)
                book.pairs[i].append((price, t))
                previous, last = price, t
            p.f.positive(prices[i])
            need(last == seq and previous == prices[i])
            capacity -= len(entries)
        return book
