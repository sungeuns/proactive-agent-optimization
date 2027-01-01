"""Reweight the observed cells. These weights are scenarios, not independent users."""

import json
import sys
from fractions import Fraction as Q
from itertools import product

from . import catch_renew_lotwake as study

OUT = study.OUT.with_name("catch-renew-lotwake-mix.json")
need = study.need
DIRECT = ("price",)
HIDDEN = ("rule", "release", "pool", "priceGap", "foreign", "known")


def rates(cases, threshold):
    groups = {}
    for name, wait in product(DIRECT + HIDDEN, (0, 360, 850)):
        matches = [r for r in cases if r["scene"] == name and r["delay"] == wait]
        need(sorted(r["mode"] for r in matches) == ["first", "repeat"])
        need(all(r["eligible"] for r in matches))
        groups[name, wait] = tuple(
            Q(sum(r["lanes"][i]["visibleMs"] >= threshold for r in matches), 2)
            for i in range(4)
        )
    need(sum(r["eligible"] for r in cases) == 42)
    return groups


def estimate(grid, price, late, received):
    """Independent weights for case type, scheduled delay and local ready signal."""
    for v in (price, late, received):
        need(type(v) is Q and 0 <= v <= 1)
    totals = [Q(0) for _ in range(4)]
    for (name, wait), cells in grid.items():
        p = price if name in DIRECT else (1 - price) / len(HIDDEN)
        fraction = late if wait == 850 else (1 - late) / 2
        for idx, outcome in enumerate(cells):
            if idx >= 2:
                outcome = received * outcome + (1 - received) * cells[idx - 2]
            totals[idx] += p * fraction * outcome
    return totals


def report():
    recorded = json.loads(study.OUT.read_bytes())
    output = {}
    prices = [Q(1, 100), Q(1, 20), Q(1, 10), Q(1, 7), Q(1, 5), Q(1, 2), Q(4, 5), Q(1)]
    lags = [Q(0), Q(1, 10), Q(1, 3), Q(1, 2), Q(4, 5), Q(1)]
    arrivals = [Q(0), Q(1, 2), Q(4, 5), Q(1)]
    for key in ("initial", "cutoff"):
        rows = recorded[key]
        scenarios = []
        for threshold in (250, 500, 750):
            grid = rates(rows["cases"], threshold)
            actual = estimate(grid, Q(1, 7), Q(1, 3), Q(1))
            need(
                [v * 42 for v in actual]
                == [
                    rows["screens"]["lanes"][k]["timely"][str(threshold)]
                    for k in study.LANES
                ]
            )
            for h, l, r in product(prices, lags, arrivals):
                timed = estimate(grid, h, l, r)
                ratio = timed[3] / timed[0] if timed[0] else None
                scenarios.append(
                    [
                        threshold,
                        str(h),
                        str(l),
                        str(r),
                        [str(v) for v in timed],
                        str(ratio) if ratio is not None else None,
                    ]
                )
        output[key] = scenarios
    return output


if __name__ == "__main__":
    data = report()
    raw = study.old.lab.canonical(data)
    if sys.argv[1:] == ["--write"]:
        with OUT.open("xb") as f:
            f.write(raw)
    need(OUT.read_bytes() == raw)
    for key, rows in data.items():
        print(key, len(rows), "weighted scenarios")
        for h in ("1/7", "1/5", "4/5"):
            print(next(r for r in rows if r[:4] == [500, h, "1/3", "1"]))
