"""Post hoc replay of private filters under imperfect simulated station updates."""

import argparse
import json
from collections import Counter
from random import Random
from typing import NamedTuple

from . import station_history as base

REPORT = base.REPORT.with_name("station-stress.json")
STEP = 900
SEED = 185017
LOSS, LATE, STALE = 1, 2, 4
PROFILES = {
    "clean": 0,
    "loss": LOSS,
    "delay": LATE,
    "stale": STALE,
    "mixed": LOSS | LATE | STALE,
}
RULES = ("any", "cut", "amount", "reserve")


class Packet(NamedTuple):
    at: int
    old: int | None
    new: int | None


def train(panel):
    """Pick quarter-hour slots using only the first four weeks."""
    slots = range(0, base.WEEK, STEP)
    timely, exact = Counter(), Counter()
    for w in panel:
        if w.first is None:
            continue
        for at in slots:
            if at < w.first:
                continue
            p = w.current(at)
            shown = at + base.DELAY
            if p is not None and p <= w.ceiling and w.current(shown) == p:
                exact[at] += 1
                if shown - w.first < STEP:
                    timely[at] += 1
    # A watch can have at most one timely grid slot. Earlier slots cannot
    # spend its one display before that first qualifying interval.
    order = sorted(slots, key=lambda t: (-timely[t], -exact[t], t))
    return order[:7], max(slots, key=lambda t: exact[t])


def faults(count, rng):
    # One draw per fault and revision, shared by every cap and decision rule.
    return [
        sum(bit for bit in (LOSS, LATE, STALE) if rng.randrange(5) == 0)
        for _ in range(count)
    ]


def deliver(w, marks, enabled):
    packets = []
    for i, (t, draw) in enumerate(zip(w.times[1:], marks, strict=True), start=1):
        fault = draw & enabled
        if fault & LOSS:
            continue
        at = t + (1800 if fault & LATE else 600)
        if at < base.WEEK:
            old, new = w.totals[i - 1 : i + 1]
            packets.append(Packet(at, old, old if fault & STALE else new))
    return sorted(packets, key=lambda p: p.at)


def run(w, packets, rule, cap, timers=(), *, read_times=None):
    """Only a delivered public pair or a fixed timer can cause a fresh read."""
    if rule not in (*RULES, "scheduled") or cap not in (2, 7):
        raise ValueError("Unknown policy or read budget")
    actions = [(at, True) for at in timers]
    for at, old, new in packets:
        cut = new is not None and (old is None or new < old)
        cheap = new is not None and new <= w.ceiling
        if (
            rule == "any"
            or (rule == "cut" and cut)
            or (rule in ("amount", "reserve") and cheap)
        ):
            actions.append((at, False))
    reads = timer_reads = 0
    last = None
    # Stable ordering gives a scheduled check priority at a tie.
    for at, timer in sorted(actions, key=lambda a: a[0]):
        shown = at + base.DELAY
        if reads == cap or shown >= base.WEEK:
            break
        if at == last:
            continue
        if rule == "reserve" and not timer and not timer_reads and reads == cap - 1:
            continue
        last = at
        reads += 1
        timer_reads += int(timer)
        if read_times is not None:
            read_times.append(at)
        price = w.current(at)
        if price is None or price > w.ceiling:
            continue
        exact = price == w.current(shown)
        timely = exact and shown - w.first < STEP
        return base.Outcome(exact, timely, not exact, reads), timer_reads
    return base.Outcome(False, False, False, reads), timer_reads


def summarize(results):
    values = [r for r, _ in results]
    return {
        "correct": sum(r.correct for r in values),
        "timely": sum(r.timely for r in values),
        "incorrect": sum(r.incorrect for r in values),
        "reads": sum(r.reads for r in values),
        "timer_reads": sum(t for _, t in results),
    }


def compare(left, right):
    pairs = [(a, b) for (a, _), (b, _) in zip(left, right, strict=True)]
    return {
        "gained": sum(a.correct and not b.correct for a, b in pairs),
        "lost": sum(b.correct and not a.correct for a, b in pairs),
        "timely_gained": sum(a.timely and not b.timely for a, b in pairs),
        "timely_lost": sum(b.timely and not a.timely for a, b in pairs),
    }


def displaced(panel, tape, outcomes, cap, fallback):
    """Replay lost pairs only, after scoring. No station identifiers leave the run."""
    counts = Counter()
    for w, packets, (kept, _), (plain, _) in zip(
        panel, tape, outcomes["reserve"], outcomes["amount"], strict=True
    ):
        if not plain.correct or kept.correct:
            continue
        times = []
        run(w, packets, "amount", cap, read_times=times)
        counts["before_timer" if times[-1] < fallback else "at_or_after_timer"] += 1
    return dict(counts)


def study(training, panel):
    order, fallback = train(training)
    rng = Random(SEED)
    masks = [faults(len(w.times) - 1, rng) for w in panel]
    results = {
        "watches": len(panel),
        "eligible": sum(w.first is not None for w in panel),
        "generated": sum(map(len, masks)),
        "fault_seed": SEED,
        "simulated_signals": True,
        "training_watches": len(training),
        "timely_slots_ranked_s": order,
        "fallback_s": fallback,
        "controls": {},
        "signals": {},
    }
    controls = {}
    for cap in (2, 7):
        controls[cap] = [run(w, (), "scheduled", cap, order[:cap]) for w in panel]
        results["controls"][str(cap)] = summarize(controls[cap])
    for label, enabled in PROFILES.items():
        tape = [deliver(w, m, enabled) for w, m in zip(panel, masks, strict=True)]
        profile = {"delivered": sum(map(len, tape))}
        for cap in (2, 7):
            outcomes = {}
            for rule in RULES:
                timers = (fallback,) if rule == "reserve" else ()
                outcomes[rule] = [
                    run(w, packets, rule, cap, timers)
                    for w, packets in zip(panel, tape, strict=True)
                ]
            profile[str(cap)] = {
                **{rule: summarize(values) for rule, values in outcomes.items()},
                "reserve_vs_amount": compare(outcomes["reserve"], outcomes["amount"]),
                "displaced_reads": displaced(panel, tape, outcomes, cap, fallback),
                "amount_vs_clock": compare(outcomes["amount"], controls[cap]),
            }
        results["signals"][label] = profile
    return results


def report():
    _, (training, *held) = base.load()
    data = study(training, [w for block in held for w in block])
    data["archive_sha256"] = base.DIGEST
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--save", action="store_true")
    mode.add_argument("--check", action="store_true")
    options = parser.parse_args()
    result = report()
    binary = (json.dumps(result, indent=2, sort_keys=True) + "\n").encode()
    if options.save:
        REPORT.write_bytes(binary)
    elif binary != REPORT.read_bytes():
        raise SystemExit("Station stress results changed")
    print(result["signals"]["mixed"])
