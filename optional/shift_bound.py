"""Post-hoc timing envelopes from the first twelve Shift traces only."""

import argparse
import hashlib
import json
from collections import Counter
from itertools import pairwise

from tools import agenda
from tools.sale_times import require

from . import shift_check as check

OUT = check.lab.kit.ROOT / "results/shift-bound.json"
TICK = 1000


def best(intervals, step=1):
    """Exact maximum overlap of inclusive intervals on an integer grid."""
    require(step > 0)
    changes = Counter()
    for lo, hi in intervals:
        first, last = -(-lo // step), hi // step
        if first <= last:
            changes[first] += 1
            changes[last + 1] -= 1
    peak = count = 0
    ranges = []
    for left, right in pairwise(sorted(k for k, v in changes.items() if v)):
        count += changes[left]
        if count > peak:
            peak, ranges = count, []
        if count and count == peak:
            ranges.append([left * step, (right - 1) * step])
    return {"possible": peak, "step_ms": step, "ranges_ms": ranges}


def deadline(created, start, end, until):
    """Latest instant of a hypothetical successful quote with a fresh proof."""
    if start <= created + agenda.n.SKEW:
        return None
    # A quote read and checked together is at most 999 ms old after rounding.
    require(agenda.n.AGE >= TICK - 1 + agenda.MINIMUM)
    return min(end - agenda.n.SKEW, until) - agenda.MINIMUM


def opportunity(row, mode):
    epoch = row["epoch"]
    lane = row["lanes"][mode]
    first, second = lane["checks"]
    begin = lane["begin"]["next"]
    policy = check.lab.lab.policy(epoch, mode)
    start = row["start"]["result"]["due"] * TICK
    end = row["end"]["result"]["due"] * TICK
    active = row["start"]["completed"]
    latest = deadline(begin, start, end, policy["until"] * TICK)
    require(latest is not None)
    # Every first public response finished before the minimum second tick.
    ready = first["at"] + policy["interval"] * TICK
    require(first["public"][0][1] <= ready <= start <= active)
    return {
        "registered": begin - epoch,
        "first": first["at"] - epoch,
        "ready": ready - epoch,
        "scheduled": start - epoch,
        "activated": active - epoch,
        "deadline": latest - epoch,
        "second_due_to_public_done": second["public"][0][1] - first["next"],
    }


def intervals(rows, anchor="first", *, delay=0, onset="activated"):
    # Each case can independently benefit from up to 'delay' ms between
    # scheduled wake and observing the price. All subsequent work is free.
    return [
        (max(r["ready"], r[onset] - delay) - r[anchor], r["deadline"] - r[anchor])
        for r in rows
    ]


def fixed(rows):
    base = intervals(rows)
    observed = max(r["second_due_to_public_done"] for r in rows)
    ends = min(hi for _, hi in base)
    starts = max(lo for lo, _ in base)
    return {
        "millisecond": best(base),
        "whole_second": best(base, TICK),
        "at_10s": sum(lo <= 10000 <= hi for lo, hi in base),
        "from_registration": best(intervals(rows, anchor="registered")),
        "even_if_active_on_schedule": best(intervals(rows, onset="scheduled")),
        "observed_max_due_to_public_done_ms": observed,
        "optimistic_variable_delay": {
            str(delay): best(intervals(rows, delay=delay))
            for delay in (observed, 1000, 1500, 1600, 1620, 1640, 1650)
        },
        "variable_delay_needed_for_all_ms": {
            "millisecond": max(0, starts - ends),
            "whole_second": max(0, starts - ends // TICK * TICK),
        },
    }


def report():
    raw = check.lab.RAW
    files = ["shift-first-runner.txt", "shift-original.zip"]
    files.extend(f"shift-{name}.json" for name in check.lab.CASES)
    hashes = {k: hashlib.sha256((raw / k).read_bytes()).hexdigest() for k in files}
    require(hashes["shift-original.zip"] == check.ORIGINAL_SHA)
    require(agenda.MINIMUM == 3400 and agenda.n.SKEW == 1000)
    measured, windows, signals = {}, {"regular": {}, "html": {}}, {}
    for name in check.lab.CASES:
        row = check.record(name, release=False)
        outcome = check.verify(name, row, check.ORIGINAL_SHA, cadence=10)
        measured[name] = {mode: v["hit"] for mode, v in outcome["methods"].items()}
        if not outcome["eligible"]:
            require(not any(measured[name].values()))
            continue
        for mode, entries in windows.items():
            entries[name] = opportunity(row, mode)
        sig = opportunity(row, "signal")
        require(sig["ready"] <= sig["activated"])
        lane = row["lanes"]["signal"]
        elapsed = lane["arrived"] - row["start"]["completed"]
        last = lane["checks"][-1]
        signals[name] = {
            "arrival_ms": elapsed,
            "quote_ms_from_activation": (
                last["checked"] - row["start"]["completed"]
                if "checked" in last
                else None
            ),
            "available_ms_from_activation": sig["deadline"] - sig["activated"],
        }
    require(set(measured) - set(signals) == {"cancel", "above"})
    require(len(signals) == 10)
    return {
        "first_trace_sha256": hashes,
        "eligible": len(signals),
        "measured": {
            "hits": {
                mode: sum(m[mode] for m in measured.values())
                for mode in check.lab.MODES
            },
            "by_case": measured,
        },
        "timing_ms": windows,
        "start_signal": signals,
        "model": {
            "single_common_cadence": {
                mode: fixed(list(rows.values())) for mode, rows in windows.items()
            },
            "start_signal_possible_by_delay_to_quote_ms": {
                str(ms): sum(
                    s["available_ms_from_activation"] >= ms for s in signals.values()
                )
                for ms in (0, 1000, 5000, 5359, 5360, 5370, 5380, 5381, 6000)
            },
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    data = report()
    if parser.parse_args().write:
        OUT.write_text(json.dumps(data, indent=2) + "\n")
    require(json.loads(OUT.read_bytes()) == data)
    print(data["measured"]["hits"])
    print(data["model"]["single_common_cadence"]["regular"]["whole_second"])
