"""Synthetic, single-ledger model. No real coupons, carts, payments or HTTP."""

from dataclasses import dataclass
from heapq import heappop, heappush

EXTRA = 302_700 - 297_700
MINIMUM_MS = 600
DURATIONS = (1, 5, 15, 30, 60)
CHANGES = range(60_100, 120_001, 100)


@dataclass(frozen=True)
class Policy:
    hold_ms: int = 5000
    closes_ms: int = 180_000
    concurrent: int = 20
    issues: int = 1200
    budget_krw: int = 500_000

    def __post_init__(self):
        if not all(type(v) is int and v >= 0 for v in vars(self).values()):
            raise ValueError("Expected nonnegative integers")
        if self.hold_ms < MINIMUM_MS:
            raise ValueError("Cannot issue a shorter window")


@dataclass(frozen=True)
class Ledger:
    # Issuance windows before any possible early use. IDs are synthetic integers.
    windows: tuple[tuple[int, int, int], ...]
    used: tuple[int, ...]
    attempts: int
    retries: int
    rejected: int
    failed_uses: int
    peak_active: int
    peak_liability: int

    @property
    def spent(self):
        return EXTRA * len(self.used)


def simulate(policy, requests, uses=(), *, burst=None):
    """Events are (millisecond, cart). Expiry precedes use, then new requests.

    One immutable decision per cart in a campaign, including refusal. A use
    means the incremental discount actually settled, not a read or click.
    Tied requests run in the supplied order; same-ms use of a new grant fails.
    Optional pacing admits at most burst per aligned hold * burst / slots interval.
    """
    if burst is not None and (
        type(burst) is not int or not 1 <= burst <= policy.concurrent
    ):
        raise ValueError("Invalid burst limit")
    events = []
    for operation, entries in enumerate((uses, requests)):
        for at, key in entries:
            if type(at) is not int or at < 0 or type(key) is not int or key < 0:
                raise ValueError("Nonnegative integer event and cart required")
            events.append((at, operation, key))
    decisions = set()
    active = set()
    expiries = []
    windows, used = [], []
    prior_interval = None
    admitted = 0
    retries = rejected = failed = peak = liability = 0
    for at, issue, key in sorted(events, key=lambda e: e[:2]):
        while expiries and expiries[0][0] <= at:
            _, previous = heappop(expiries)
            active.discard(previous)
        if not issue:
            if key not in active:
                failed += 1
            else:
                active.remove(key)
                used.append(key)
            continue
        if key in decisions:
            retries += 1
            continue
        decisions.add(key)
        until = min(at + policy.hold_ms, policy.closes_ms)
        exposure = EXTRA * (len(used) + len(active) + 1)
        interval = at * policy.concurrent // (policy.hold_ms * (burst or 1))
        if interval != prior_interval:
            admitted = 0
            prior_interval = interval
        if (
            until - at < MINIMUM_MS
            or len(active) >= policy.concurrent
            or len(windows) >= policy.issues
            or exposure > policy.budget_krw
            or (burst is not None and admitted >= burst)
        ):
            rejected += 1
            continue
        active.add(key)
        admitted += 1
        heappush(expiries, (until, key))
        windows.append((key, at, until))
        peak = max(peak, len(active))
        liability = max(liability, exposure)
    return Ledger(
        tuple(windows),
        tuple(used),
        len(decisions) + retries,
        retries,
        rejected,
        failed,
        peak,
        liability,
    )


def stream():
    return tuple((i * 100, i) for i in range(1200))


def available(windows, delay_ms, changes=CHANGES):
    """No exercise before one restoration. Stop arrivals at each possible change.

    Restricting the original windows to their prefix is exact because future
    requests cannot displace grants. For this calculation, all same-price
    carts seek to redeem at the same delay after the public cap returns.
    """
    if type(delay_ms) is not int or delay_ms < 0:
        raise ValueError("Nonnegative delay required")
    return tuple(
        sum(at < change and change + delay_ms < until for _, at, until in windows)
        for change in changes
    )


def periods(policy, per_wave, *, repeat=False):
    """24 releases. First 'per_wave' of 20 carts try to exercise before reopening."""
    if type(per_wave) is not int or not 0 <= per_wave <= 20:
        raise ValueError("Invalid use count")
    requests, uses = [], []
    for turn in range(24):
        for j in range(20):
            at = 5000 * turn
            key = j if repeat else turn * 20 + j
            requests.append((at, key))
            if j < per_wave:
                uses.append((at + 4999, key))
    return simulate(policy, requests, uses)


def main():
    print(
        "Synthetic stream: burst, seconds, issued, peak open, peak KRW, (min/mean/max/zeros) after change at 0/3/5s"
    )
    for burst in (None, 10, 5, 1):
        for seconds in DURATIONS:
            row = simulate(Policy(hold_ms=1000 * seconds), stream(), burst=burst)
            eligible = []
            for delay in (0, 3000, 5000):
                counts = available(row.windows, delay)
                eligible.append(
                    (
                        min(counts),
                        round(sum(counts) / len(counts), 3),
                        max(counts),
                        counts.count(0),
                    )
                )
            print(
                burst or "first",
                seconds,
                len(row.windows),
                row.peak_active,
                row.peak_liability,
                eligible,
            )
        single = simulate(Policy(), [(0, i) for i in range(20)], burst=burst)
        print("burst issued", len(single.windows))
    print(
        "Synthetic waves: mode, attempts to use per wave, issued, repeats, refused, settled, peak KRW, paid KRW"
    )
    for name, policy, repeat in [
        ("same carts", Policy(), True),
        ("new carts", Policy(), False),
        ("100 grants", Policy(issues=100), False),
        ("slots only", Policy(budget_krw=480 * EXTRA), False),
    ]:
        for uses in (0, 2, 5, 20):
            row = periods(policy, uses, repeat=repeat)
            print(
                name,
                uses,
                len(row.windows),
                row.retries,
                row.rejected,
                len(row.used),
                row.peak_liability,
                row.spent,
            )


if __name__ == "__main__":
    main()
