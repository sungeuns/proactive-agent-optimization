"""Exact single-watch polling bounds. No HTTP, scheduler or agent runtime."""

import argparse
import itertools
import json
from fractions import Fraction
from pathlib import Path

REPORT = Path(__file__).resolve().parents[1] / "results/wake-bounds.json"


def ceildiv(n, d):
    return (n + d - 1) // d


def plan(first, last, width):
    """Probe at the latest eligible tick for the earliest uncovered start."""
    if first < 1 or first > last or width < 1:
        raise ValueError("empty start range or unusable sale")
    return [min(s + width - 1, last) for s in range(first, last + 1, width)]


def hits(starts, ticks, width):
    return [s for s in starts if any(s <= t < s + width for t in ticks)]


def optimum(n, width):
    """Worst requests and sum until first hit across n equally likely starts."""
    full, tail = divmod(n, width)
    return ceildiv(n, width), width * full * (full + 1) // 2 + tail * (full + 1)


def live(margin):
    starts = range(2, 11)
    width = 3 - margin
    lanes = {
        "five": [5, 10],
        "two": list(range(2, 13, 2)),
        "optimal": plan(2, 10, width),
    }
    # An independent brute-force certificate, including all legal 1..12 probes.
    frontier = []
    for budget in range(len(lanes["optimal"]) + 1):
        best = max(
            len(hits(starts, ticks, width))
            for ticks in itertools.combinations(range(1, 13), budget)
        )
        if best != min(len(starts), budget * width):
            raise ValueError("frontier mismatch")
        frontier.append(best)
    stale = {}
    for delay in range(width):
        # All counterfactual pairs, not a probability model for revisions.
        stale[delay] = [
            hits(starts, [predicted + delay], width) for predicted in starts
        ]
    return {
        "margin": margin,
        "width": width,
        "maxHitsByBudget": frontier,
        "blind": {
            k: {"ticks": v, "startsHit": hits(starts, v, width)}
            for k, v in lanes.items()
        },
        "predictedStartPlusDelay": {str(k): v for k, v in stale.items()},
        "bounded": [scenario(9, width, error) for error in (0, 1, 2, 4)],
    }


def scenario(n, width, error):
    """The largest possible support after one approved estimate, clipped to n."""
    blind, _ = optimum(n, width)
    count = min(n, 2 * error + 1)
    informed, _ = optimum(count, width)
    return {
        "error": error,
        "possibleStarts": count,
        "reads": informed,
        "factor": [round((blind + c) / (informed + c), 4) for c in range(3)],
    }


def threshold(n, width, goal, fixed):
    """Invert the exact worst-case ratio. Also budget known-missing fallbacks."""
    blind, _ = optimum(n, width)
    limit = (blind + fixed) // goal - fixed
    if limit < 1:
        return {
            "goal": goal,
            "fixed": fixed,
            "maxError": None,
            "knownMissingFraction": None,
        }
    fraction = Fraction(blind + fixed - goal * (1 + fixed), goal * (blind - 1))
    return {
        "goal": goal,
        "fixed": fixed,
        "maxError": (limit * width - 1) // 2,
        "knownMissingFraction": str(fraction),
    }


def day(duration, margin):
    n, width = 86400 - duration, duration - margin
    if not 0 < width <= duration < 86400:
        raise ValueError("invalid day")
    blind, total = optimum(n, width)
    # Check the actual covering scan, including its last partial block.
    ticks = plan(1, n, width)
    i = spent = 0
    for s in range(1, n + 1):
        if ticks[i] < s:
            i += 1
        if not s <= ticks[i] < s + width:
            raise ValueError("missed sale")
        spent += i + 1
    if len(ticks) != blind or spent != total:
        raise ValueError("count mismatch")
    return {
        "duration": duration,
        "margin": margin,
        "possibleStarts": n,
        "width": width,
        "blindWorst": blind,
        "blindTotalUntilHit": spent,
        "blindMeanUniform": round(total / n, 4),
        "uniformExactFactor": [round((total / n + c) / (1 + c), 4) for c in range(3)],
        "oneProbeMaxError": (width - 1) // 2,
        "bounded": [
            scenario(n, width, e) for e in (0, 30, 60, 120, 300, 900, 3600, 43200)
        ],
        "targets": [
            threshold(n, width, goal, c) for goal in (10, 100) for c in range(3)
        ],
    }


def report():
    return {
        "unit": "integer start seconds, read at tick+0.15, exclusive end",
        "fixedCosts": ["extra GETs", "including registration", "also one checkout"],
        "scope": "one fully contained sale, constant eligibility, fresh reads, no transport",
        "liveGrid": [live(m) for m in (0, 1, 2)],
        "day": [day(d, m) for d in (3600, 900, 300) for m in (0, 30, 60, 120)],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    data = report()
    if args.write:
        REPORT.write_text(json.dumps(data, indent=2) + "\n")
    elif data != json.loads(REPORT.read_text()):
        raise SystemExit("saved wake bounds differ")
    print("Verified 3 small frontiers and 12 daily polling grids")


if __name__ == "__main__":
    main()
