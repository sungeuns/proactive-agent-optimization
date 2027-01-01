"""Reweight measured latency over a hypothetical shared public request schedule.

Each possible eligible arrival position gets equal weight. This code never
shares or transmits a saved response, a private cart or a customer's budget.
"""

from bisect import bisect_right
from dataclasses import dataclass
from itertools import pairwise
from random import Random
from statistics import mean, median

from . import lantern_limit as evidence

PIN = "ca6497eed68ee7f42855c42f0493a291965abe418911567b432213e887fbd348"
RUNS = 256
SEED = 149
US = 1000  # Times in the arrival model are integer microseconds.
RESERVE = 600 * US
CUTOFF = 900 * US


@dataclass(frozen=True)
class Timing:
    first: int
    cart: int
    last: int
    other: int

    @property
    def total(self):
        return self.first + self.cart + self.last + self.other


def timings():
    """Keep all parts of a successful live return from one real run together."""
    evidence.require(evidence.PIN == PIN, "Different latency archive")
    doc = evidence.load()
    audited = evidence.check(doc)
    profiles = []
    for row, result in zip(doc["rows"], audited, strict=True):
        if row["kind"] != "release":
            continue
        arm = row["arms"]["live"]
        evidence.require(result["arms"]["live"]["success"], "Missing positive")
        first, last = arm["reads"]
        (cart,) = arm["carts"]
        parts = [log["finish"] - log["start"] for log in (first, cart, last)]
        residual = arm["finish"] - arm["start"] - sum(parts)
        evidence.require(min(parts) > 0 and residual >= 0, "Bad service intervals")
        profiles.append(Timing(*parts, residual))
    evidence.require(len(profiles) == 16, "Incomplete release set")
    return tuple(profiles)


def batches(arrivals, wait, cutoff=None):
    """Emit (departure, size). Input is sorted. Never extend a batch on arrival."""
    if wait < 0 or any(a > b for a, b in pairwise(arrivals)):
        raise ValueError("Require a nonnegative wait and ordered arrivals")
    index = 0
    while index < len(arrivals):
        first = arrivals[index]
        depart = first + wait
        if cutoff is not None:
            depart = max(first, min(cutoff, depart))
        stop = bisect_right(arrivals, depart, lo=index)
        yield depart, stop - index
        index = stop


@dataclass(frozen=True)
class Simulation:
    n: int
    public_reads: tuple[int, ...]
    wait_ms: float
    timely: float
    immediate: float

    def traffic(self, k):
        if type(k) is not int or not 0 <= k <= self.n:
            raise ValueError("Invalid eligible count")
        direct = 2 * self.n + 3 * k
        totals = [g + 3 * k for g in self.public_reads]
        return (
            direct,
            mean(totals),
            direct * len(totals) / sum(totals),
            sum(total * 10 <= direct for total in totals),
        )


def simulate(
    profiles, registration_ms, return_ms, wait_ms, *, n=100, tail_ms=1000, guarded=False
):
    """Assume stable terms per stage and no queue outside the host's own wait."""
    args = (registration_ms, return_ms, wait_ms, n, tail_ms)
    if not all(type(t) is int and t >= 0 for t in args) or not 1 <= n <= 100:
        raise ValueError("Invalid arrival settings")
    elapsed = sorted(t.total * US for t in profiles)
    if not elapsed or elapsed[0] <= 0:
        raise ValueError("Invalid latency profile")
    rng = Random(SEED)

    def arrivals(width_ms):
        return sorted(int(rng.random() * width_ms * US) for _ in range(n))

    deadline = (return_ms + tail_ms) * US
    cutoff = deadline - CUTOFF if guarded else None
    wait = wait_ms * US
    counts = []
    held = ready = direct = 0
    for _ in range(RUNS):
        enrollment = arrivals(registration_ms)
        wake = arrivals(return_ms)
        reads = sum(1 for _ in batches(enrollment, wait))
        held -= sum(wake)
        direct += sum(bisect_right(elapsed, deadline - RESERVE - t) for t in wake)
        for depart, size in batches(wake, wait, cutoff):
            reads += 1
            held += size * depart
            ready += size * bisect_right(elapsed, deadline - RESERVE - depart)
        counts.append(reads)
    samples = RUNS * n * len(elapsed)
    return Simulation(
        n, tuple(counts), held / (RUNS * n * US), ready / samples, direct / samples
    )


def fixed_band(n, k, width_ms, tail_ms, worst_ms):
    """Exploratory bounds for two equal windows and a fixed integer wait.

    Each stage may use at most floor((2n - 27k)/20) batches in the
    worst case. A batch beginning on the last possible arrival must
    still leave the full service interval plus the dispatch reserve.
    """
    if (
        not all(type(t) is int and t >= 0 for t in (n, k, width_ms, tail_ms, worst_ms))
        or not 1 <= k <= n <= 100
    ):
        raise ValueError("Invalid band inputs")
    cap = (2 * n - 27 * k) // 20
    if cap < 1:
        return None
    lo = (width_ms + cap - 1) // cap
    hi = tail_ms - RESERVE // US - worst_ms
    return (lo, hi) if lo <= hi else None


def main():
    data = timings()
    for field in ("first", "cart", "last", "other", "total"):
        values = [getattr(t, field) for t in data]
        print(field, "min median max ms", min(values), median(values), max(values))
    worst = max(t.total for t in data)
    for n, k, pad in ((100, 1, 0), (93, 1, 0), (94, 1, 0), (100, 1, 5), (100, 2, 0)):
        print(
            "fixed band, n k extra-ms",
            n,
            k,
            pad,
            fixed_band(n, k, 1000, 1000, worst + pad),
        )
    print(
        "n register return tail wait guard k individual grouped ratio x10-count wait-ms immediate% grouped%"
    )

    def show(reg, back, wait, *, n=100, tail=1000, guard=False, counts=(1,)):
        out = simulate(data, reg, back, wait, n=n, tail_ms=tail, guarded=guard)
        for k in counts:
            direct, total, ratio, hit = out.traffic(k)
            print(
                n,
                reg,
                back,
                tail,
                wait,
                int(guard),
                k,
                direct,
                f"{total:.2f} {ratio:.2f} {hit}/{RUNS} {out.wait_ms:.2f} {out.immediate:.2%} {out.timely:.2%}",
            )

    for width in (0, 1000, 10000, 60000):
        for wait in (0, 100, 125, 250, 1000):
            show(width, width, wait)
    for width in (0, 1000):
        for wait in (250, 1000):
            show(width, width, wait, guard=True)
    for wait in (0, 100, 125, 250, 1000):
        for guard in (False, True):
            show(1000, 1000, wait, tail=0, guard=guard)
    for n in (10, 25, 50, 100):
        show(1000, 1000, 125, n=n)
    show(60000, 0, 125)
    for width, wait in ((0, 0), (1000, 125)):
        show(width, width, wait, counts=(0, 1, 5, 6, 7, 10, 100))


if __name__ == "__main__":
    main()
