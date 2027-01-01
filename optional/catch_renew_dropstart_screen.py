"""Independent first-DOM results and local alarm clock sensitivity only."""

import json
from collections import Counter
from hashlib import sha256
from pathlib import Path
from statistics import median

PATH = (
    Path(__file__).resolve().parents[1] / "results/measured/catch-renew-dropstart.json"
)
PIN = "c5a8169a99cb60a63cabe293709199cef1e70337b86c08b855f28535dec8682d"
MODES = ("current", "basic", "dates", "sticker", "markup", "json", "firm")
SHIFTS = (-200, -100, -50, 0, 20, 30, 40, 50, 100, 200)


def frozen():
    raw = PATH.read_bytes()
    if sha256(raw).hexdigest() != PIN:
        raise ValueError("DropStart input drift")
    return json.loads(raw)


def extent(values):
    values = list(values)
    return [min(values), median(values), max(values)] if values else []


def first(c, m):
    index = MODES.index(m)
    for s in c["samples"]:
        amount = s["values"][index]
        if amount is not None:
            return s["at"], amount
    return None, None


def truth(c):
    amount = c["check"]["amount"]
    return amount if amount and amount <= 110000 else None


def outcome(c, m):
    t, amount = first(c, m)
    expected = truth(c)
    if t is None:
        return "missed" if expected else "quiet"
    if not c["plan"]["open"] <= t < c["plan"]["close"]:
        return "outside"
    if expected is None:
        return "ineligible"
    return "valid" if amount == expected else "wrong_total"


def margins(cases, m):
    successful = [c for c in cases if outcome(c, m) == "valid"]
    times = [(c, first(c, m)[0]) for c in successful]
    remaining = [c["plan"]["close"] - t for c, t in times]
    return {
        "counts": dict(Counter(outcome(c, m) for c in cases)),
        "left_ms": extent(remaining),
        "at_least_100_250_500": [
            sum(x >= n for x in remaining) for n in (100, 250, 500)
        ],
        "before_resume": sum(t < c["resume"] for c, t in times),
        "decision_to_dom": extent(
            t
            - next(
                w["result"]["added"][m]["at"]
                for w in c["worker"][-2:]
                if m in w["result"]["added"]
            )
            for c, t in times
        ),
    }


def shift(candidate, delta):
    # This what-if moves only the local alarm relative to the merchant. Keep
    # the observed restart, worker and frame processing lags. No cart fallback.
    ready = candidate["restored"] or candidate["worker"][3]["at"]
    alarm = candidate["worker"][-2]
    wake = alarm["wake"]
    start = candidate["plan"]["open"]
    end = candidate["plan"]["close"]
    offset = max(ready, wake - delta) - max(ready, wake)
    saved = alarm["result"]["added"]["firm"]["at"]
    t = first(candidate, "firm")[0] + offset
    if not wake <= saved + offset + delta < end:
        return "held", None, False
    return (
        ("early" if t < start else "late" if t >= end else "valid"),
        end - t,
        saved + offset < start,
    )


def sensitivity(fixed, delta):
    rows = [shift(c, delta) for c in fixed]
    return {
        "counts": dict(Counter(result for result, _, _ in rows)),
        "usable_500": sum(
            result == "valid" and left >= 500 for result, left, _ in rows
        ),
        "decision_before_open": sum(early for _, _, early in rows),
    }


def report(doc):
    cases = [c for run in doc["runs"] for c in run["cases"]]
    fixed = [c for c in cases if c["fixed"] and truth(c)]
    late = [c for c in cases if c["gap"] == 80 and c["restart"]]
    common = [
        first(c, "current")[0] - first(c, "firm")[0]
        for c in cases
        if outcome(c, "current") == outcome(c, "firm") == "valid"
    ]
    return {
        "cases": len(cases),
        "paired_valid": len(common),
        "paired_simultaneous": common.count(0),
        "paired_other_current_minus_firm_ms": sorted(d for d in common if d),
        "frames": sum(len(c["samples"]) for c in cases),
        "eligible": sum(truth(c) is not None for c in cases),
        "outage_ms": extent(c["resume"] - c["cut"] for c in cases),
        "restart_gap_ms": extent(
            c["restored"] - c["killed"] for c in cases if c["restart"]
        ),
        "resume_after_open_at_80_restart": extent(
            c["resume"] - c["plan"]["open"] for c in late
        ),
        "resume_after_open_at_80_no_restart": extent(
            c["resume"] - c["plan"]["open"]
            for c in cases
            if c["gap"] == 80 and not c["restart"]
        ),
        "modes": {m: margins(cases, m) for m in MODES},
        "fixed_eligible": len(fixed),
        "fixed_decided_before_resume": sum(
            c["worker"][-2]["result"]["added"]["firm"]["at"] < c["resume"]
            for c in fixed
        ),
        "fixed_first_after_resume_ms": sorted(
            first(c, "firm")[0] - c["resume"]
            for c in fixed
            if first(c, "firm")[0] >= c["resume"]
        ),
        "fixed_current": margins(fixed, "current"),
        "fixed_firm": margins(fixed, "firm"),
        "fixed_left_at_restart": extent(
            c["plan"]["close"] - first(c, "firm")[0] for c in fixed if c["restart"]
        ),
        "fixed_left_without_restart": extent(
            c["plan"]["close"] - first(c, "firm")[0] for c in fixed if not c["restart"]
        ),
        "alarm_clock_ms": {str(d): sensitivity(fixed, d) for d in SHIFTS},
    }


if __name__ == "__main__":
    print(json.dumps(report(frozen()), indent=2))
