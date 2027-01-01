"""Secondary analysis of late enrollment. No identifiers, prices or timelines saved."""

import argparse
from collections import Counter
from pathlib import Path

from tools import lantern_latch_pulse_gap_window_overlap_partial as device

from . import lantern_latch_pulse_gap_window_overlap_partial as audit
from . import lantern_latch_pulse_gap_window_overlap_partial_join_db as db
from . import lantern_latch_pulse_gap_window_overlap_partial_run as base
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import digest, need

PLAN = base.PLAN.with_name(base.STEM + "-join-plan.ko.md")
PLAN_SHA = "29d1245aa52487ee5a28e00fd3b99c9a5e6a1300497072cbe638d33368063af7"
FILE = base.FILE.with_name(base.STEM + "-join.json")
CASES = {"catalog": False, "continuous": True}
POLICIES = {"opening": False, "waiting": True}
LENGTHS = (2, 8)


def sources():
    need(digest(PLAN.read_bytes()) == PLAN_SHA)
    files = [
        __file__,
        db.__file__,
        device.__file__,
        device.batch.__file__,
        device.one.__file__,
        device.one.merchant.__file__,
    ]
    return {
        "plan": PLAN_SHA,
        "parent": audit.PIN,
        "files": {Path(p).name: digest(Path(p).read_bytes()) for p in files},
    }


def first(bits):
    return (bits & -bits).bit_length() - 1


def crossings(rows):
    return {
        (i, t)
        for i, row in enumerate(rows)
        for t in range(2, len(row))
        if row[t - 1 : t + 1] == "HL"
    }


def simulate(rows, k, continuous, wait):
    # Bit t corresponds to hour t. A shared gap closes every earlier watch.
    masks = [base.masks(row) for row in rows]
    public = [base.visible(gaps, k) & ~1 for _, gaps in masks]
    any_row = 0
    for times in public:
        any_row |= times
    recent = 0
    for lag in range(1, k):
        recent |= any_row << lag
    breaks = 0 if continuous else any_row & ~recent
    starts, closed, found = {}, {}, set()
    for i, (times, (events, _)) in enumerate(zip(public, masks, strict=True)):
        candidate = times if wait else times & 2
        if not candidate:
            continue
        start = starts[i] = first(candidate)
        after = breaks & ~((1 << (start + 1)) - 1)
        eligible = times & (times << 1) & events
        if after:
            stop = closed[i] = first(after)
            eligible &= (1 << stop) - 1
        while eligible:
            found.add((i, first(eligible)))
            eligible &= eligible - 1
    return starts, closed, found


def evaluate(shops, replay=True):
    sections = [rows for shop in shops for rows in base.chunks(shop, 500)]
    checks = Counter()
    results = {}
    totals = Counter()
    for rows in sections:
        truth = crossings(rows)
        totals.update(
            {
                "sections": 1,
                "watches": len(rows),
                "target": len(truth),
                "with_target": int(bool(truth)),
            }
        )
        label = "empty" if not truth else "single" if len(rows) == 1 else "multiple"
        sample = checks[label] < 3
        if sample:
            checks[label] += 1
        for k in LENGTHS:
            bucket = results.setdefault(str(k), {})
            for name, continuous in CASES.items():
                strategies = bucket.setdefault(name, {})
                previous = set()
                for policy, wait in POLICIES.items():
                    starts, closed, found = simulate(rows, k, continuous, wait)
                    if sample and replay:
                        measured = db.replay(rows, k, continuous, wait)
                        need(measured == (starts, closed, found))
                        totals["sqlite_replays"] += 1
                    need(previous <= found <= truth)
                    stats = strategies.setdefault(policy, Counter())
                    stats.update(
                        {
                            "enrolled": len(starts),
                            "late": sum(t > 1 for t in starts.values()),
                            "closed": len(closed),
                            "found": len(found),
                            "with_found": int(bool(found)),
                            "additional": len(found - previous) if wait else 0,
                        }
                    )
                    previous = found
    return {"totals": totals, "sample": checks, "windows": results}


def collect():
    src = sources()
    prior = audit.read()["retail"]
    meta, shops = base.data.retail()
    exact(meta, prior["source"])
    result = evaluate(shops)
    exact(sources(), src)
    return {"sources": src, **result}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", required=True, action="store_true")
    parser.parse_args()
    need(FILE.resolve() == FILE and not FILE.exists())
    raw = canonical(collect())
    with FILE.open("xb") as f:
        f.write(raw)
    print(raw.decode(), digest(raw))
