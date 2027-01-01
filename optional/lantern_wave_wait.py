"""Virtual deadlines for already authorized public reads. No merchant or client I/O."""

from bisect import bisect_right
from dataclasses import dataclass
from itertools import pairwise
from random import Random

from . import lantern_limit as evidence
from . import lantern_wave_arrivals as prior
from .lantern_wave_arrivals import RESERVE, RUNS, SEED, US

MODES = ("now", "fixed", "adjust")
WAIT = 125 * US
N = 100


@dataclass(frozen=True)
class Durations:
    """Microseconds from departure to cart opening, cart end, then handoff."""

    first: int
    cart: int
    final: int

    @property
    def total(self):
        return self.first + self.cart + self.final


def traces():
    """Use actual stage boundaries, including overhead before the cart."""
    previous = prior.timings()  # Verify the pinned archive and all 43 cases.
    data = []
    for row in evidence.load()["rows"]:
        if row["kind"] != "release":
            continue
        arm = row["arms"]["live"]
        (cart,) = arm["carts"]
        data.append(
            Durations(
                (cart["start"] - arm["start"]) * US,
                (cart["finish"] - cart["start"]) * US,
                (arm["finish"] - cart["finish"]) * US,
            )
        )
    for row, source in zip(data, previous, strict=True):
        evidence.require(row.total == source.total * US, "Changed timing profile")
    return tuple(data)


def bounds(data, booked_ms=0):
    if type(booked_ms) is not int or booked_ms < 0 or not data:
        raise ValueError("Require an estimated workload and timing samples")
    return Durations(
        max(t.first for t in data) + booked_ms * US,
        max(t.cart for t in data),
        max(t.final for t in data),
    )


def dispatch(first, deadline, budget, mode):
    """Use only the first arrival, pinned deadline and predeclared service limits."""
    if (
        mode not in MODES
        or type(budget) is not Durations
        or not all(
            type(x) is int and x >= 0
            for x in (first, deadline, budget.first, budget.cart, budget.final)
        )
        or min(budget.first, budget.cart, budget.final) <= 0
    ):
        raise ValueError("Invalid timing policy")
    latest = deadline - RESERVE - budget.total
    if first > latest:
        return None
    if mode == "now":
        return first
    if mode == "fixed":
        return first + WAIT if first + WAIT <= latest else None
    return min(first + WAIT, latest)


def assignments(wake, deadline, budget, mode):
    """Ordered arrivals. Stop when even the next grant cannot be scheduled."""
    if any(x > y for x, y in pairwise(wake)):
        raise ValueError("Out of order")
    i = 0
    while i < len(wake):
        at = dispatch(wake[i], deadline, budget, mode)
        if at is None:
            return
        stop = i + 1 if mode == "now" else bisect_right(wake, at, lo=i)
        yield at, stop - i
        i = stop


def thresholds(data, budget, extra):
    """Work needed before attempting a cart, re-reading, or handing off.

    Each successive gate only observes the time spent so far. Sorting the
    thresholds lets the replay count every eligible position without sampling
    a private shopper or using future durations to choose the departure.
    """
    if len(extra) != 3 or not all(type(x) is int and x >= 0 for x in extra):
        raise ValueError("Invalid simulated delay")
    paths = []
    for t in data:
        first = t.first + extra[0] * US
        cart = t.cart + extra[1] * US
        final = t.final + extra[2] * US
        quote = first + budget.cart + budget.final
        recheck = max(quote, first + cart + budget.final)
        delivered = max(recheck, first + cart + final)
        paths.append((quote, recheck, delivered))
    return tuple(sorted(col) for col in zip(*paths, strict=True))


@dataclass(frozen=True)
class Score:
    calls: float
    held_ms: float | None
    read: float
    cart: float
    recheck: float
    timely: float
    complete_tenfold: int


def simulate(data, mode, *, booked_ms=0, extra=(0, 0, 0), tail_ms=1000):
    """Two one-second arrival windows, one eligible user, no server queues."""
    if type(tail_ms) is not int or tail_ms < 0:
        raise ValueError("Invalid return tail")
    budget = bounds(data, booked_ms)
    quote, verify, show = thresholds(data, budget, extra)
    deadline = (1000 + tail_ms) * US
    rng = Random(SEED)
    count = reads = served = waiting = quoted = checked = success = 0
    for _ in range(RUNS):
        register = sorted(int(rng.random() * 1000 * US) for _ in range(N))
        wake = sorted(int(rng.random() * 1000 * US) for _ in range(N))
        groups = N if mode == "now" else sum(1 for _ in prior.batches(register, WAIT))
        hits = sent = 0
        for depart, size in assignments(wake, deadline, budget, mode):
            groups += 1
            sent += size
            waiting += size * depart
            remaining = deadline - RESERVE - depart
            quoted += size * bisect_right(quote, remaining)
            checked += size * bisect_right(verify, remaining)
            hits += size * bisect_right(show, remaining)
        waiting -= sum(wake[:sent])
        served += sent
        success += hits
        reads += groups
        if hits == N * len(data) and (groups + 3) * 10 <= 2 * N + 3:
            count += 1
    denom = RUNS * N * len(data)
    # Eligible position is independent of the ordering and latency profile.
    return Score(
        reads / RUNS + (2 * quoted + checked) / denom,
        waiting / (served * US) if served else None,
        served / (RUNS * N),
        quoted / denom,
        checked / denom,
        success / denom,
        count,
    )


def main():
    data = traces()
    print("calibrated microseconds", bounds(data))
    print(
        "tail booked extra(three stages) policy requests wait-ms read cart recheck timely complete-tenfold"
    )

    def compare(booked, extra, tail=1000):
        for mode in MODES:
            s = simulate(data, mode, booked_ms=booked, extra=extra, tail_ms=tail)
            held = "-" if s.held_ms is None else f"{s.held_ms:.2f}"
            print(
                tail,
                booked,
                extra,
                mode,
                f"{s.calls:.2f}",
                held,
                f"{s.read:.3%} {s.cart:.3%} {s.recheck:.3%} {s.timely:.3%}",
                s.complete_tenfold,
            )

    for pad in (0, 4, 5, 50, 100, 129, 130, 200):
        compare(pad, (pad, 0, 0))
    for delay in ((100, 0, 0), (0, 100, 0), (0, 0, 100)):
        compare(0, delay)
        compare(129, delay)
    compare(129, (0, 0, 0))
    compare(0, (0, 0, 0), tail=0)
    compare(0, (0, 0, 0), tail=500)
    compare(129, (0, 0, 0), tail=500)


if __name__ == "__main__":
    main()
