"""Move the first pull against two fixed latency traces, without touching a live store."""

import json
import sys
from collections import Counter
from typing import NamedTuple

from . import catch_renew_dispatch as trial
from . import catch_renew_dispatch_pace as pace
from . import catch_renew_evidence as evidence
from .catch_renew_dispatch import ROOT, need, sha

PLAN = ROOT / "research/catch-renew-phase-frontier-plan.ko.md"
PLAN_SHA = "7bcd45da56fb275ce1d1c012e29bfe0c9ade80cdb55ddc4bffef7563628edf86"
OUT = ROOT / "results/measured/catch-renew-phase-frontier.json"
PERIOD = 2000
DEADLINES = (3000, 5000, 7000)
HOLD = 1400
OFFSETS = (0, 100, 200, 300, 400, 500, 750, 1000, 1250, 1500, 1750, 1999)
LAGS = (0, 100, 300, 500, 800, 1000, 1500)
AGENTS = 2000
WIDTHS = (1, 100, 200, 400, 800, 2000)


class Trace(NamedTuple):
    run: str
    source: str
    block: str
    case: str
    delays: tuple
    original: int


class Counts(NamedTuple):
    fit: int
    requests: int
    early: int
    late: int
    collision: int
    upper: int


def traces():
    need(sha(PLAN.read_bytes()) == PLAN_SHA)
    need(sha(evidence.FRESH.read_bytes()) == evidence.PIN)
    second = json.loads(evidence.FRESH.read_bytes())
    trial.audit(second)
    for run, doc in (("pace", pace.verified()), ("device", second)):
        events = doc["data"]["events"]
        for lane, source in ((0, "html"), (2, "jsonld")):
            for j, event in enumerate(events):
                block = "before" if j < 3 else "slow" if j < 9 else "recovery"
                need(event["case"].startswith("slow") == (block == "slow"))
                zero = event["slate"]["base"] * 1000
                delays = []
                sent = 0
                for k, slot in enumerate(event["slots"]):
                    start = zero + 1000 + k * PERIOD
                    h = slot["results"][lane]["host"]
                    need(h["status"] in ("sent", "late"))
                    need(h["ticket"]["due"] == zero + DEADLINES[k])
                    read = h["loaded"] - start
                    ready = h.get("submit", h["received"]) - start
                    need(0 <= read <= ready < PERIOD)
                    sent += int(h["status"] == "sent")
                    delays.append((read, ready))
                t = Trace(
                    run,
                    source,
                    block,
                    event["case"].removeprefix("slow"),
                    tuple(delays),
                    sent,
                )
                result = score(t.delays, 1000)
                need(result.fit == sent and result.requests == 3)
                yield t


def ceiling(finishes, first):
    """Hindsight bound. Enumerate all nonempty subsets of three submission slots.

    Finishes include the screen hold. For k accepted slots the k latest
    deadlines in ascending order dominate every other assignment. Earlier
    deadlines can be exchanged towards earlier slots without hurting success.
    """
    a, b, c = finishes
    if (
        first == 0
        and a < 3000
        and b < 5000
        and c < 7000
        and a + HOLD <= b
        and b + HOLD <= c
    ):
        return 3
    if first == 0 and a < 5000 and ((a + HOLD <= b < 7000) or (a + HOLD <= c < 7000)):
        return 2
    if b < 5000 and b + HOLD <= c < 7000:
        return 2
    return int(finishes[first] < 7000)


def score(delays, phase, opened=0):
    """Causal earliest-deadline choice. Slot latency is a fixed external input.

    Each quote resolves inside its 2 s slot, so carts cannot overlap.
    The next screen may still be occupied from the previous slot.
    """
    need(
        type(phase) is int
        and phase >= 0
        and type(opened) is int
        and 0 <= opened < PERIOD
    )
    need(len(delays) == 3)
    fit = requests = early = late = collision = free = rank = 0
    ends = []
    for index, (read, ready) in enumerate(delays):
        need(0 <= read <= ready < PERIOD)
        start = phase + index * PERIOD
        while rank < 3 and start + read + HOLD >= DEADLINES[rank]:
            rank += 1
        ends.append(start + ready + HOLD)
        if rank == 3:
            continue
        due = DEADLINES[rank]
        rank += 1
        requests += 1
        if start < opened:
            early += 1
        elif start + ready + HOLD >= due:
            late += 1
        elif start + ready < free:
            collision += 1
        else:
            free = start + ready + HOLD
            fit += 1
    upper = ceiling(ends, int(phase < opened))
    need(fit <= upper and fit + early + late + collision == requests <= 3)
    return Counts(fit, requests, early, late, collision, upper)


def total(rows):
    return Counts(*(sum(values) for values in zip(*rows, strict=True)))


def strict_starts(delays, phase):
    """Additional constraint in the live pilot. Block even the next check
    during screen occupancy. Preserve the minimum interval after a slip.
    """
    fit = rank = requests = 0
    start = phase
    for read, ready in delays:
        while rank < 3 and start + read + HOLD >= DEADLINES[rank]:
            rank += 1
        if rank == 3:
            break
        end = start + ready + HOLD
        requests += 1
        if end < DEADLINES[rank]:
            fit += 1
            start = max(start + PERIOD, end)
        else:
            start += PERIOD
        rank += 1
    return fit, requests


def restricted(observations):
    curve = [
        tuple(
            sum(col)
            for col in zip(
                *(strict_starts(t.delays, p) for t in observations), strict=True
            )
        )
        for p in range(PERIOD)
    ]
    return {
        "peak": max(x[0] for x in curve),
        "curve_fit_requests": bands(curve),
        "samples": {
            str(p): list(curve[p]) for p in sorted(set(OFFSETS) | {160, 240, 280, 320})
        },
        "range_200_to_320": [
            min(x[0] for x in curve[200:321]),
            max(x[0] for x in curve[200:321]),
        ],
    }


def bands(curve):
    """Run-length encoding with both phase endpoints included."""
    results = []
    for i, v in enumerate(curve):
        if not results or results[-1][2:] != list(v):
            results.append([i, i, *v])
        else:
            results[-1][1] = i
    return results


def profile(curve):
    n = max(r.fit for r in curve)
    ranges = bands(curve)
    return {
        "best": n,
        "best_intervals": [
            [a, b] for a, b, k in bands([(r.fit,) for r in curve]) if k == n
        ],
        "phase_sum": total(curve)._asdict(),
        "samples": {str(i): curve[i]._asdict() for i in OFFSETS},
        "curve": ranges,
    }


def admissions(width, rate):
    need(type(width) is int and 1 <= width <= PERIOD)
    need(rate is None or (type(rate) is int and 1 <= rate <= AGENTS))
    arrivals = [i * width // AGENTS for i in range(AGENTS)]
    admitted = arrivals.copy()
    if rate:
        for i in range(rate, AGENTS):
            admitted[i] = max(arrivals[i], admitted[i - rate] + 1)
    need(admitted[-1] < PERIOD)
    return arrivals, admitted


def crowd(curve, width, rate):
    arrivals, admitted = admissions(width, rate)
    peak = max(Counter(t // 100 for t in arrivals).values())
    return {
        "spread_ms": width,
        "capacity_per_ms": rate,
        "peak_arrivals_in_100ms": peak,
        "peak_delay_ms": max(a - b for a, b in zip(admitted, arrivals, strict=True)),
        "fit_sum": sum(curve[t].fit for t in admitted),
    }


def budgets(curves, width, rate, n):
    """Post hoc sensitivity against the stricter of two controls.

    Look only at the consecutive interval from zero. A later accidental
    improvement does not widen the budget. Stop on any unequal call count.
    """
    offsets = admissions(width, rate)[1]
    mass = Counter(offsets)
    control = curves[1000]
    need(control.requests == n and control.fit < n)
    # Shift the same arrival pattern to put its admission midpoint at
    # 1,000 ms (or 999.5 ms). Also compare to the original single-user
    # phase. Don't credit a new method for overloading the control.
    origin = 1000 - (offsets[-1] + 1) // 2
    exact = (n - control.fit) * AGENTS
    matched = sum(n - curves[origin + t].fit for t in offsets)
    baseline = min(exact, matched)
    limits = {"no_miss": -1, "x100": -1, "x10": -1}
    first = None
    for gap in range(origin + 1):
        if any(curves[origin + t].requests != n for t in mass):
            break
        if any(curves[t + gap].requests != n for t in mass):
            break
        misses = sum((n - curves[t + gap].fit) * k for t, k in mass.items())
        if gap == 0:
            first = misses
        for label, within in (
            ("no_miss", misses == 0),
            ("x100", misses * 100 <= baseline),
            ("x10", misses * 10 <= baseline),
        ):
            if within and limits[label] == gap - 1:
                limits[label] = gap
        if limits["x10"] != gap:
            break
    return {
        "spread_ms": width,
        "capacity_per_ms": rate,
        "matched_control_start": origin,
        "matched_control_misses": matched,
        "fixed_control_misses": exact,
        "misses_at_zero": first,
        "max_contiguous_extra_ms": limits,
    }


def run():
    observations = list(traces())
    need(len(observations) == 48)
    # All approval delays are less than one period. The second and third
    # starts are always after opening, even for the late-activation stress.
    curves = []
    for phase in range(PERIOD + max(LAGS)):
        curves.append(total(score(t.delays, phase) for t in observations))
    cycle = curves[:PERIOD]
    failed_first = [
        total(score(t.delays, p, max(LAGS)) for t in observations)
        for p in range(max(LAGS))
    ]
    opening = {}
    for lag in LAGS:
        fixed = failed_first[:lag] + cycle[lag:]
        after = curves[lag : lag + PERIOD]
        opening[str(lag)] = {
            "scheduled": {str(i): fixed[i].fit for i in OFFSETS},
            "scheduled_peak": max(r.fit for r in fixed),
            "scheduled_sum": sum(r.fit for r in fixed),
            "applied": {str(i): after[i].fit for i in OFFSETS},
            "applied_sum": sum(r.fit for r in after),
        }
    breakdown = {}
    for label, attr, value in [
        ("pace", "run", "pace"),
        ("device", "run", "device"),
        ("html", "source", "html"),
        ("jsonld", "source", "jsonld"),
        ("before", "block", "before"),
        ("slow", "block", "slow"),
        ("recovery", "block", "recovery"),
        ("first_slow", "block", "slow"),
        ("first_recovery", "block", "recovery"),
    ]:
        group = [t for t in observations if getattr(t, attr) == value]
        if label.startswith("first"):
            group = [
                t for t in group if t.case == ("357" if value == "slow" else "573")
            ]
        breakdown[label] = {
            "n": len(group) * 3,
            "fit": {
                str(i): sum(score(t.delays, i).fit for t in group) for i in OFFSETS
            },
        }
    paired = {}
    for obs in observations:
        paired.setdefault((obs.run, obs.source, obs.case), {})[obs.block == "slow"] = (
            obs.delays
        )
    need(len(paired) == 24)
    changes = {}
    for initial_slow, label in (
        (True, "recover_after_first"),
        (False, "slow_after_first"),
    ):
        hybrid = [
            d[initial_slow][:1] + d[not initial_slow][1:] for d in paired.values()
        ]
        changes[label] = profile(
            [total(score(d, i) for d in hybrid) for i in range(PERIOD)]
        )
    holds = [b for t in observations for a, b in t.delays]
    return {
        "note": "Timing feasibility only. Replayed delays and synthetic changes. No new displays.",
        "plan_sha256": PLAN_SHA,
        "source_sha256": [pace.PIN, evidence.PIN],
        "n": 3 * len(observations),
        "n_hybrid": 3 * len(paired),
        "latency_range_ms": [min(holds), max(holds)],
        "columns": ["from_ms", "to_ms", *Counts._fields],
        "base": profile(cycle),
        "post_hoc_block_until_clear": restricted(observations),
        "split": breakdown,
        "activation_ms": opening,
        "within_episode": changes,
        "arrivals": [crowd(cycle, w, r) for w in WIDTHS for r in (None, 1, 4)],
        "post_hoc_capacity": [
            budgets(curves, w, r, 3 * len(observations))
            for w in (400, 500)
            for r in (1, 2, 3, 4, 5)
        ],
    }


def main():
    data = run()
    text = json.dumps(data, sort_keys=True, indent=2) + "\n"
    if sys.argv[1:] == ["--write"]:
        OUT.write_text(text, encoding="utf-8")
    need(json.loads(OUT.read_bytes()) == data)
    print(
        "Phase frontier",
        data["n"],
        data["base"]["best_intervals"],
        data["base"]["phase_sum"],
    )


if __name__ == "__main__":
    main()
