"""Exact synthetic phase sweeps for a revised check time. No network I/O."""

import argparse
import json
from pathlib import Path

FILE = Path(__file__).resolve().parents[1] / "results/lantern-chime-cadence.json"
PERIODS = (30, 60, 120, 300, 900, 3600, 10800, 21600, 86400)
# All times are seconds from actual start. All revisions precede both schedules.
CASES = {
    "unchanged": (0, ()),
    "advance": (3600, ((-60, 0),)),
    "two_advances": (3600, ((-600, 1800), (-60, 0))),
    "restore": (0, ((-120, 7200), (-60, 0))),
    "early_flips": (0, ((-600, -300), (-330, -120), (-150, 0))),
    "early_flips_advance": (3600, ((-600, -300), (-330, -120), (-150, 0))),
}
METHODS = ("future", "replace", "reserve")
WINDOW = 300
WORK = 5
RESPONSE = 1


def received(period, phase, changes):
    # One GET can coalesce revisions. Retain only the newest visible version.
    observed = {}
    for changed, target in changes:
        get = changed + (phase - changed) % period
        observed[get + RESPONSE] = target
    return observed


def run(original, events, method):
    """Return attempted product reads and whether one completed in time."""
    reads = []
    timer = original
    reserve = original if method == "reserve" else None
    for at, updated in (*events.items(), (None, None)):
        while timer is not None or reserve is not None:
            due = min(x for x in (timer, reserve) if x is not None)
            if at is not None and at <= due:
                break
            if due == reserve:
                reserve = None
            if due == timer:
                timer = None
            reads.append(due)
            hit = 0 <= due and due + WORK < WINDOW
            if hit or len(reads) == 2:
                return reads, hit
        if at is not None:
            if reserve is not None and reads:
                # The first speculative probe failed. Keep one original slot.
                timer = None
            elif method == "future" and updated < at:
                timer = None
            else:
                timer = max(updated, at)
    return reads, False


def evaluate(original, changes, period):
    out = {
        key: {
            "ok": 0,
            "lost_original": 0,
            "reads": 0,
            "lost_replace": 0,
            "gain_replace": 0,
        }
        for key in METHODS
    }
    baseline = 0 <= original and original + WORK < WINDOW
    versions = 0
    for phase in range(period):
        events = received(period, phase, changes)
        versions += len(events)
        outcomes = {key: run(original, events, key) for key in METHODS}
        matched = outcomes["replace"][1]
        for key, (reads, hit) in outcomes.items():
            row = out[key]
            row["ok"] += hit
            row["reads"] += len(reads)
            row["lost_original"] += baseline and not hit
            row["lost_replace"] += matched and not hit
            row["gain_replace"] += hit and not matched
    return {
        "phases": period,
        "original_ok": int(baseline) * period,
        "revision_bodies": versions,
        "scores": out,
    }


def stages(period, trigger, lead):
    # x=1..period seconds to receive the revision, y=0..trigger-1 to see it.
    hits = sum(
        max(0, min(trigger, lead - x + 1)) for x in range(1, min(period, lead) + 1)
    )
    return {"phases": period * trigger, "ok": hits}


def paired_daily():
    """Exactly two GETs per day. The seller suggests a 600 s editing window."""
    day = 86400
    slots = {
        "aligned_12h": (599, 43799),
        "inside_5m": (299, 599),
        "disjoint": (245, 599),
    }
    covered = {}
    for name, times in slots.items():
        # Next GET must be close enough for the sale to still be actionable.
        covered[name] = {
            (get - lag) % day
            for get in times
            for lag in range(60 + WINDOW - WORK - RESPONSE)
        }
    hinted = set(range(600))
    base = covered["aligned_12h"]
    return {
        name: {
            "get_at": slots[name],
            "inside": len(solved & hinted),
            "outside": len(solved - hinted),
            "gain": len(solved - base),
            "loss": len(base - solved),
            "all": len(solved),
        }
        for name, solved in covered.items()
    }


def data():
    return {
        "model": "synthetic seconds, 1s GET, 5s validation and display",
        "sale_seconds": WINDOW,
        "scenarios": {
            key: {
                "initial": original,
                "edits": edits,
                "by_period": {p: evaluate(original, edits, p) for p in PERIODS},
            }
            for key, (original, edits) in CASES.items()
        },
        "two_stages": {
            p: {
                "future": stages(p, 900, 60),
                "catchup": stages(p, 900, 60 + WINDOW - WORK - 1),
            }
            for p in PERIODS
        },
        "steady_daily_gets": {p: 86400 // p for p in PERIODS},
        "two_gets_per_day": paired_daily(),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    options = parser.parse_args()
    payload = (json.dumps(data(), indent=2, sort_keys=True) + "\n").encode()
    if options.write:
        FILE.write_bytes(payload)
    if FILE.read_bytes() != payload:
        raise SystemExit("Cadence data differs")
    print("Verified iCalendar cadence sweep")
