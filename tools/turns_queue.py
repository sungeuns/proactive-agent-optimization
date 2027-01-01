"""Plan the next checks from anonymous local history. Does not confirm or send alerts."""

import argparse
import json
from collections import Counter
from pathlib import Path

MODES = ("arrival", "rotate", "fresh", "reserve")
MAX = 100000


def require(ok):
    if not ok:
        raise ValueError("Inconsistent anonymous allocation history")


def indices(row, n):
    require(type(row) is list and len(row) <= n)
    require(all(type(i) is int and 1 <= i <= n for i in row))
    require(len(row) == len(set(row)))
    return set(row)


class Queue:
    def __init__(self, owners):
        require(type(owners) is list and 0 < len(owners) <= MAX)
        require(all(type(i) is int and 1 <= i <= MAX for i in owners))
        self.owners = dict(enumerate(owners, 1))
        self.first = {}
        self.tries = Counter()
        self.served = Counter()
        self.closed = set()
        self.turn = 0

    def candidates(self, public, withdrawn):
        n = len(self.owners)
        return indices(public, n) - self.closed - indices(withdrawn, n)

    def record(self, public, withdrawn, checks, done):
        active = self.candidates(public, withdrawn)
        n = len(self.owners)
        require(indices(done, n) <= indices(checks, n) <= active)
        for i in active:
            self.first.setdefault(i, self.turn)
        self.tries.update(checks)
        self.served.update(self.owners[i] for i in checks)
        self.closed.update(withdrawn)
        self.closed.update(done)
        self.turn += 1

    def select(self, public, withdrawn, limit, mode):
        require(type(limit) is int and 0 <= limit <= MAX and mode in MODES)
        active = self.candidates(public, withdrawn)
        if mode == "arrival":
            return sorted(active)[:limit]
        priority = []
        if mode == "reserve" and limit:
            older = active.intersection(self.first)
            if older:
                # A previously tried failure must not pin the reserved seat forever.
                i = min(
                    older,
                    key=lambda w: (
                        self.tries[w],
                        self.first[w],
                        self.served[self.owners[w]],
                        w,
                    ),
                )
                priority.append(i)
                active.remove(i)

        def rank(w):
            return (mode != "rotate" and w in self.first, self.tries[w])

        loads = Counter(self.owners[i] for i in priority)
        order = []
        for i in sorted(active, key=lambda w: (rank(w), w)):
            owner = self.owners[i]
            order.append((rank(i), self.served[owner] + loads[owner], i))
            loads[owner] += 1
        return priority + [x[-1] for x in sorted(order)[: limit - len(priority)]]


def plan(data):
    require(
        type(data) is dict and set(data) == {"owners", "history", "current", "limit"}
    )
    q = Queue(data["owners"])
    require(type(data["history"]) is list and len(data["history"]) <= 366)
    for item in data["history"]:
        require(
            type(item) is dict
            and set(item) == {"public", "withdrawn", "checks", "done"}
        )
        q.record(**item)
    today = data["current"]
    require(type(today) is dict and set(today) == {"public", "withdrawn"})
    active = q.candidates(**today)
    return {
        "eligible_for_check": len(active),
        "new": len(active - set(q.first)),
        "choices": {m: q.select(**today, limit=data["limit"], mode=m) for m in MODES},
    }


def unique(pairs):
    d = dict(pairs)
    require(len(pairs) == len(d))
    return d


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("input", type=Path)
    args = p.parse_args()
    try:
        with args.input.open("rb") as f:
            raw = f.read(1048577)
        require(len(raw) <= 1048576)
        result = plan(json.loads(raw.decode("utf8"), object_pairs_hook=unique))
    except (ValueError, OSError, RecursionError):
        p.error("Check anonymous positions against examples/turns/next.json")
    print(json.dumps(result, indent=2))
