"""Stress the fixed last check with small overruns on the held-out price windows."""

import argparse
import json
from pathlib import Path

from optional import mobile_timing as study
from pilot.offerwatch.scripts.watch import plan

PATH = study.OUTPUT.with_name("mobile-delay.json")
DELAYS = (15, 16, 30, 60, 75, 180, 300)
LEAD = 3600


def hits(spans, starts, actual):
    return {
        i
        for i, s in enumerate(spans)
        if any(s.start <= t <= s.stop - actual - LEAD for t in starts)
    }


def matrix(spans, duration):
    first = duration // 2 - 315
    plans = {a: plan(duration, LEAD, a, first)["offsets_seconds"] for a in DELAYS}
    out = {}
    for delay in DELAYS:
        base = hits(spans, plans[15], delay)
        by_allowance = {}
        for budget, starts in plans.items():
            got = hits(spans, starts, delay)
            by_allowance[str(budget)] = {
                "hits": len(got),
                "gained": len(got - base),
                "lost": len(base - got),
            }
        out[str(delay)] = {
            "can_fit": sum(s.stop - s.start >= LEAD + delay for s in spans),
            "budget": by_allowance,
        }
    return {"spans": len(spans), "by_delay": out}


def run(extra):
    base = json.loads(study.FOLLOW.read_bytes())
    _, panels = study.load(extra)
    out = {}
    for name, months in base.items():
        duration = study.diesel.WEEK if name == "fuel" else study.spot.DAY
        for month, ref in months.items():
            spans = panels[name][month][1]
            rows = matrix(spans, duration)
            if (
                rows["by_delay"]["15"]["budget"]["15"]["hits"]
                != ref["move_last"]["hits"]
            ):
                raise ValueError("Unexpected replay")
            out.setdefault(name, {})[month] = rows
    study.write_or_compare(PATH, out)


def validate(data):
    original = json.loads(study.FOLLOW.read_bytes())
    assert data.keys() == original.keys()
    for name, months in data.items():
        assert months.keys() == original[name].keys()
        for month, rows in months.items():
            prior = rows["spans"]
            grid = rows["by_delay"]
            assert set(grid) == set(map(str, DELAYS))
            assert (
                grid["15"]["budget"]["15"]["hits"]
                == original[name][month]["move_last"]["hits"]
            )
            for delay in DELAYS:
                line = grid[str(delay)]
                assert prior >= line["can_fit"] >= 0
                prior = line["can_fit"]
                base = line["budget"]["15"]["hits"]
                for b in DELAYS:
                    row = line["budget"][str(b)]
                    assert row["hits"] == base + row["gained"] - row["lost"]
                    assert 0 <= row["hits"] <= prior
                    if b < delay:
                        assert row == {"hits": base, "gained": 0, "lost": 0}
                    if delay > 15:
                        assert row["hits"] <= grid["15"]["budget"][str(b)]["hits"]


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--extra", type=Path)
    args = cli.parse_args()
    if args.extra:
        run(args.extra)
    validate(json.loads(PATH.read_bytes()))
