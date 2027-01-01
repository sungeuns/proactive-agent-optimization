"""Offline timing ceilings and exact public-read tradeoffs for Rollcall."""

import argparse
import json
from fractions import Fraction
from hashlib import sha256
from math import comb
from pathlib import Path

FILE = Path(__file__).resolve().parents[1] / "results/lantern-rollcall-sweep.json"
SLOTS = 26
ORDER = tuple(
    sorted(range(SLOTS), key=lambda i: sha256(f"rollcall-{i}".encode()).digest())
)
ELIGIBLE = frozenset(range(4, SLOTS))
OFFSETS = {
    **dict.fromkeys(range(2, 26, 5), None),
    **dict.fromkeys(range(4, 26, 5), 1),
    **dict.fromkeys(range(5, 26, 5), -1),
}
TIMERS = ("batch", "spread", "yesterday", "adjacent_posthoc")


def timers(method, sku, start, phase):
    if method == "batch":
        first = 6
    elif method == "spread":
        first = sku % 13
    elif method in ("yesterday", "adjacent_posthoc"):
        first = start if start < 13 else 13 + (start - 13 + 1) % 13
    else:
        raise ValueError(method)
    gap = -1 if method == "adjacent_posthoc" else 13
    return ((first + phase) % SLOTS, (first + phase + gap) % SLOTS)


def fixed(method, phase=0, lifetime=1):
    """Zero processing delay. The observation horizon ends after slot 25."""
    hits = set()
    directory = method in ("directory", "faults")
    reads = SLOTS if directory else 0
    for start, sku in enumerate(ORDER):
        if sku == 3:  # Consent withdrawn after registration.
            continue
        if directory:
            if phase:
                raise ValueError("Only timers rotate")
            delta = OFFSETS.get(start, 0) if method == "faults" else 0
            times = () if delta is None else (start + delta,)
        else:
            times = timers(method, sku, start, phase)
        reads += len(times)
        if sku in ELIGIBLE and any(start <= t < start + lifetime for t in times):
            hits.add(sku)
    return hits, reads


def reserved(n, background=0, completeness=100):
    """n distinct list slots plus at most n details, one per watched location.

    Each location has one uniformly placed target and b distinct irrelevant
    updates sampled without replacement from its 25 other slots. No limit on
    simultaneous reads inside a slot. The target signal alone may be omitted.
    """
    if not (1 <= n <= SLOTS and 0 <= background < SLOTS and 0 <= completeness <= 100):
        raise ValueError("Invalid schedule")
    # If the target is in sampled position i, all i earlier positions must
    # be free of background updates to avoid using up that location's read.
    qty = sum(comb(SLOTS - 1 - i, background) for i in range(n))
    timely = Fraction(completeness, 100)
    rate = timely * Fraction(qty, SLOTS * comb(SLOTS - 1, background))
    # When target is present, all b+1 signals must miss to save a detail.
    # When omitted, the b background slots alone are marginally uniform.
    silent = timely * Fraction(
        comb(SLOTS - n, background + 1), comb(SLOTS, background + 1)
    )
    silent += (1 - timely) * Fraction(
        comb(SLOTS - n, background), comb(SLOTS, background)
    )
    return rate, n * (2 - silent)


def adaptive(n, slots=SLOTS):
    """Spend remaining budget on further lists when earlier lists were empty.

    Clean signals only. Count all C(slots,n) assignments of watched slots.
    At slot t, j earlier targets imply t+j reads already used. Cost increases
    monotonically, so we can reach t iff at least two reads still remain.
    """
    if not 1 <= n <= slots:
        raise ValueError("Invalid watch count")
    lists = hits = 0
    for t in range(slots):
        for j in range(min(t, n - 1) + 1):
            if t + j > 2 * n - 2:
                break
            histories = comb(t, j)
            lists += histories * comb(slots - t, n - j)
            hits += histories * comb(slots - t - 1, n - j - 1)
    worlds = comb(slots, n)
    return Fraction(hits, worlds * n), Fraction(lists + hits, worlds)


def latest_hits(n, slots=SLOTS):
    """Minimum clean adaptive hits: put all empty list responses first."""
    if not 1 <= n <= slots:
        raise ValueError("Invalid watch count")
    return max(0, (2 * n - (slots - n)) // 2)


def prior_filter(background, phase=0):
    """Post hoc: ignore updates before yesterday's slot minus one.

    The 26 lists still cost 26 reads. Each watched location can consume one
    more. Compute expected discoveries among the original 22 eligible items.
    """
    if not 0 <= background < SLOTS:
        raise ValueError("Invalid background count")
    hits = 0
    for start, sku in enumerate(ORDER):
        yesterday = timers("yesterday", sku, start, phase)[0]
        earliest = max(0, yesterday - 1)
        if sku in ELIGIBLE and earliest <= start:
            # Any irrelevant update between earliest and start wins the race.
            hits += comb(SLOTS - 1 - (start - earliest), background)
    return Fraction(hits, comb(SLOTS - 1, background))


def recorded(pair):
    rate, calls = pair
    return [str(rate), str(calls)]


def data():
    previous = fixed("yesterday")[0]
    methods = (*TIMERS, "directory", "faults")
    base = {}
    for method in methods:
        hits, calls = fixed(method)
        base[method] = {
            "public_reads": calls,
            "hits": len(hits),
            "gain_over_yesterday": len(hits - previous),
            "loss_to_yesterday": len(previous - hits),
        }
    return {
        "model": "Offline eligible product reads, zero latency, no display or checkout",
        "slot_order_loc": [i + 1 for i in ORDER],
        "eligible": len(ELIGIBLE),
        "fixed": base,
        "timer_phase_hits": {
            m: [len(fixed(m, phase)[0]) for phase in range(SLOTS)] for m in TIMERS
        },
        "lifetime_slots_1_to_26": {
            m: [len(fixed(m, lifetime=k)[0]) for k in range(1, SLOTS + 1)]
            for m in methods
        },
        "noise_per_watched_branch": {
            str(b): {
                "first_signal_expected_hits": str(Fraction(len(ELIGIBLE), b + 1)),
                "prior_filter_expected_hits_by_phase_posthoc": [
                    str(prior_filter(b, p)) for p in range(SLOTS)
                ],
            }
            for b in range(SLOTS)
        },
        "synthetic": {
            "columns": ["eligible_hit_fraction", "expected_public_reads"],
            "keys": "number of watched locations, all eligible, budget 2n",
            "adaptive_clean": {
                str(n): recorded(adaptive(n)) for n in range(1, SLOTS + 1)
            },
            "adaptive_clean_min_hits": {
                str(n): latest_hits(n) for n in range(1, SLOTS + 1)
            },
            "reserved_by_extra_updates_0_to_25": {
                str(n): [recorded(reserved(n, b)) for b in range(SLOTS)]
                for n in range(1, SLOTS + 1)
            },
            "reserved_clean_by_signal_percent": {
                str(p): [recorded(reserved(n, 0, p)) for n in range(1, SLOTS + 1)]
                for p in (50, 75, 80, 90, 95, 100)
            },
        },
    }


def verify(write=False):
    raw = (json.dumps(data(), indent=2, sort_keys=True) + "\n").encode()
    if write:
        FILE.write_bytes(raw)
    if FILE.read_bytes() != raw:
        raise ValueError("Rollcall sweep differs")
    print("Verified offline Rollcall timing and budget sweep")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    verify(parser.parse_args().write)
