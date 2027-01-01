"""Retrospective sensitivity to inter-shop clock disagreement and point sampling."""

import json
import sys
from itertools import product

from . import catch_renew_rival as live
from .catch_renew_rival import need, same

OUT = live.OUT.with_name("catch-renew-rival-clock.json")
CLOCKS = (0, 25, 50, 75, 90, 100, 110, 125, 150, 200, 250, 300, 400, 500)


def windows(panels, relative=0, margin=0):
    return [
        (max(a, c + relative) + margin, min(b, d + relative) - margin)
        for (a, b, x), (c, d, y) in product(*panels)
        if x > 100000
        and y > 100000
        and min(b, d + relative) - max(a, c + relative) >= 100 + 2 * margin
    ]


def clocks(cases, error):
    # Scroll the two clocks through every integral relative offset.
    # Conservative width removes two one-clock uncertainties.
    trials = 4 * error + 1
    counts = {
        "error": error,
        "offsets": trials,
        "opportunities": 16 * trials,
        "quiet": 8 * trials,
        "rawTrue": 0,
        "rawFalse": 0,
        "guardTrue": 0,
        "guardFalse": 0,
        "alignedGuard": 0,
        "alwaysGuard": 0,
    }
    for panels, label in cases:
        all_shifts = True
        counts["alignedGuard"] += int(bool(windows(panels, 0, error)))
        for delta in range(-2 * error, 2 * error + 1):
            raw = bool(windows(panels, delta))
            guard = bool(windows(panels, delta, error))
            counts["raw" + str(label)] += raw
            counts["guard" + str(label)] += guard
            all_shifts &= guard
        counts["alwaysGuard"] += all_shifts
    need(counts["guardFalse"] == 0 and counts["guardTrue"] <= counts["rawTrue"])
    return counts


def sample(cases, step):
    # Observation times are tied to the same period and phase for both shops.
    # Count only coverage by two points 100ms apart in one certified interval.
    pair = single = 0
    for panels, label in cases:
        spans = windows(panels)
        need(bool(spans) == label)
        for phase in range(step):
            t = panels[0][0][0] + phase
            first = [(l + (t - l) % step, r) for l, r in spans]
            single += any(x < r for x, r in first)
            pair += any(x + ((100 + step - 1) // step) * step < r for x, r in first)
    return {"step": step, "targets": 16 * step, "one": single, "two": pair}


def payload():
    cases = [
        (e["periods"], e["eligible"])
        for e in live.payload()["events"]
        if e["case"] in live.ORDER
    ]
    need(sum(c for _, c in cases) == 16 and len(cases) == 24)
    return {
        "source": live.PINS,
        "clock": [clocks(cases, t) for t in CLOCKS],
        "samples": [
            sample(cases, t) for t in [25, 50, 100, 150, 200, 250, 300, 500, 1000]
        ],
    }


def main():
    data = payload()
    if sys.argv[1:] == ["--write"]:
        OUT.write_text(json.dumps(data, indent=2) + "\n")
    same(data, json.loads(OUT.read_bytes()), "clock replay")
    print(
        len(data["clock"]), "clock bounds and", len(data["samples"]), "cadences checked"
    )


if __name__ == "__main__":
    main()
