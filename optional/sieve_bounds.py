"""When is a quote indispensable for exact, immediate publication?

All amounts are nonnegative integers. A key names one immutable additive
surcharge within the life of this single product's observation history.
"""

import hashlib
import json
from functools import cache
from itertools import product
from pathlib import Path

from tools.sale_times import require, unique

ROOT = Path(__file__).resolve().parents[1]
PLAN = ROOT / "research/sieve-bounds-plan.ko.md"
OUT = ROOT / "results/sieve-bounds.json"
PLAN_PIN = "bd3f730a3401f814912e2cd7857fd692ac0fee817d9227f169fff7bbf01756bb"
FEES = range(3)
WORLDS = tuple(product(FEES, repeat=2))
EVENTS = (None,) + tuple(
    (unit, key, low, high)
    for unit, key, low, high in product((0, 2), range(2), FEES, FEES)
    if low <= high
)


class Sieve:
    """One fixed scope and cohort. The caller must supply trustworthy bounds."""

    def __init__(self, cap):
        require(type(cap) is int and cap >= 0)
        self.cap = cap
        self.first = self.second = cap + 1
        self.domain = {}
        self.blocked = False

    def step(self, event, quote):
        """Return (published amount or None, key charged or None) for one tick."""
        require(not self.blocked, "Rebuild this scope before continuing.")
        if event is None:
            return None, None
        # Do not let a bad certificate or an indeterminate quote quietly advance
        # the clock. An actor must rebuild from reliable data to resume.
        self.blocked = True
        unit, key, lo, hi = event
        require(all(type(n) is int and n >= 0 for n in (unit, key, lo, hi)))
        prev_lo, prev_hi = self.domain.get(key, (lo, hi))
        lo, hi = max(lo, prev_lo), min(hi, prev_hi)
        require(lo <= hi, "Inconsistent fee bounds.")
        self.domain[key] = (lo, hi)
        charged = amount = None
        if unit + lo < self.second:
            if lo < hi:
                value = quote(key)
                require(type(value) is int and lo <= value <= hi, "Untrusted fee.")
                charged = key
                self.domain[key] = (value, value)
                lo = value
            if unit + lo < self.second:
                amount = unit + lo
                self.first, self.second = (
                    min(self.first, amount),
                    max(self.first, amount),
                )
        self.blocked = False
        return amount, charged


@cache
def reference(rows, world, cap):
    """Union the first two actual opportunities for every admissible budget."""
    values = [None if e is None else e[0] + world[e[1]] for e in rows]
    calendar = [None] * len(rows)
    for budget in range(cap + 1):
        hits = [i for i, x in enumerate(values) if x is not None and x <= budget]
        for i in hits[:2]:
            calendar[i] = values[i]
    return tuple(calendar)


@cache
def prefix_worlds(events):
    """Use public bounds only, never the future suffix or private spending limit."""
    return tuple(
        world
        for world in WORLDS
        if all(e is None or e[2] <= world[e[1]] <= e[3] for e in events)
    )


@cache
def constraints(events, cap, actual):
    """Keep earlier deadlines even when later disclosures identify the fee."""
    if not events:
        return frozenset(), (), 0
    rows = tuple(None if e is None else e[:2] for e in events)
    wanted = reference(rows, actual, cap)
    before = constraints(events[:-1], cap, actual)[0]
    seen = {e[1] for e in rows if e is not None}
    differ = []
    for alt in prefix_worlds(events):
        if reference(rows, alt, cap) != wanted:
            differ.append(sum(1 << key for key in seen if actual[key] != alt[key]))
    return before.union(differ), wanted, len(differ)


def least_sets(events, cap, actual):
    """Find every smallest subset distinguishing each output by its deadline."""
    differ, wanted, alternatives = constraints(events, cap, actual)
    available = sum(1 << key for key in {e[1] for e in events if e is not None})
    tested = [mask for mask in range(4) if mask & available == mask]
    valid = [mask for mask in tested if all(mask & diff for diff in differ)]
    optimum = min(mask.bit_count() for mask in valid)
    return (
        tuple(mask for mask in valid if mask.bit_count() == optimum),
        wanted,
        len(tested),
        alternatives,
    )


def audit(path, cap, actual, stats):
    machine = Sieve(cap)
    paid = 0
    issued = []
    stats["histories"] += 1
    for i, e in enumerate(path):
        amount, charge = machine.step(e, actual.__getitem__)
        issued.append(amount)
        if e is not None:
            stats["observed"] += 1
            if e[2] != e[3]:
                stats["uncertain_rows"] += 1
        if charge is not None:
            require(not (paid & (1 << charge)))
            paid |= 1 << charge
            stats["quotes"] += 1
            stats["silent_quotes"] += int(amount is None)
        stats["published"] += int(amount is not None)
        best, wanted, tested, different = least_sets(path[: i + 1], cap, actual)
        require(tuple(issued) == wanted and best == (paid,), "Non-minimal prefix.")
        stats["prefixes"] += 1
        stats["subset_checks"] += tested
        stats["contradictory_outputs"] += different


def report():
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_PIN)
    result = {"plan": PLAN_PIN, "events": len(EVENTS), "rows": []}
    for size in range(4):
        block = {
            "length": size,
            "histories": 0,
            "excluded": 0,
            "observed": 0,
            "uncertain_rows": 0,
            "published": 0,
            "quotes": 0,
            "silent_quotes": 0,
            "prefixes": 0,
            "subset_checks": 0,
            "contradictory_outputs": 0,
        }
        for path in product(EVENTS, repeat=size):
            feasible = prefix_worlds(path)
            block["excluded"] += 5 * (len(WORLDS) - len(feasible))
            for cap in range(5):
                for world in feasible:
                    audit(path, cap, world, block)
        result["rows"].append(block)
        constraints.cache_clear()
        prefix_worlds.cache_clear()
        reference.cache_clear()
    return result


def load():
    saved = json.loads(OUT.read_text(), object_pairs_hook=unique)
    require(saved == report(), "Quote audit failed.")
    return saved


if __name__ == "__main__":
    data = load()
    print("Verified", sum(r["prefixes"] for r in data["rows"]), "prefixes.")
