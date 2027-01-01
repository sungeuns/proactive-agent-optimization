"""Paired cart measurements and a post hoc replay from the last public GET."""

import argparse
import json
from statistics import median

from tools.sale_times import require

from . import swift_check as primary
from . import swift_repeat as repeat

RESULT = primary.RESULT.with_name("swift-pairs.json")
MODES = primary.lab.MODES
PAIRS = {"html": ("html", "htmlbatch"), "api": ("api", "batch")}
GROUPS = {
    "base": ("new", "later", "blind"),
    "transport": ("delay",),
    "boundary": primary.lab.STRESS,
    "controls": ("cancel", "above"),
    "rotation": repeat.ROTATIONS,
    "no_delay_repeat": ("nearby",),
}
# Integer quarters keep exact equality on the side of attempting a cart.
QUARTERS = {"0.5": 2, "0.75": 3, "1": 4, "1.25": 5}
COSTS = ("http", "bytes", "sql", "callbacks", "cpu_us")


def skip(elapsed, left, calls, factor):
    require(type(elapsed) is int and elapsed > 0 and type(left) is int)
    require(calls in (2, 3) and factor in QUARTERS)
    return 4 * left < elapsed * calls * QUARTERS[factor]


def sample(raw, case, mode):
    lane = raw["lanes"][mode]
    measured = case["methods"][mode]
    check = lane["checks"][-1]
    if not case["eligible"]:
        require(not measured["carts"] and not check["private"] and not measured["hit"])
        return None
    (notice,) = lane["events"]
    (signal,) = raw["ops"][notice["op"]]["capture"]
    event = signal["event"]
    require(event["kind"] == "active" and type(event["end"]) is int)
    cutoff = event["end"] * 1000 - 4400
    ((start, done, status, size),) = check["public"]
    require(status == 200 and size > 0 and raw["release"] <= start < done)
    # Decide with the configured protocol, never the observed private duration.
    calls = 2 if primary.lab.batch(mode) else 3
    estimates = {
        factor: skip(done - start, cutoff - done, calls, factor) for factor in QUARTERS
    }
    require(cutoff == raw["epoch"] + case["deadline_ms"])
    require(check["spent"] == 1 and len(check["private"]) == calls)
    require(not measured["hit"] or check["checked"] <= cutoff)
    return {
        "public_ms": done - start,
        "left_ms": cutoff - done,
        "calls": calls,
        "hit": measured["hit"],
        "skip": estimates,
    }


def gate(rows):
    actual = [r for r in rows if r is not None]
    counts = {}
    for factor in QUARTERS:
        skipped = [r for r in actual if r["skip"][factor]]
        lost = sum(r["hit"] for r in skipped)
        counts[factor] = {
            "skipped": len(skipped),
            "lost": lost,
            "skipped_misses": len(skipped) - lost,
            "saved_http": sum(r["calls"] for r in skipped),
        }
    return {
        "carts": len(actual),
        "valid": sum(r["hit"] for r in actual),
        "factors": counts,
    }


def paired(cases, serial, batch):
    """All medians of differences compare two arms on the very same trial."""
    pairs = [
        (r["methods"][serial], r["methods"][batch], r["release_ms"]) for r in cases
    ]
    for a, b, _ in pairs:
        require(a["carts"] == b["carts"] and a["http"] - b["http"] == a["carts"])
    carts = [p for p in pairs if p[0]["carts"]]
    both = [p for p in carts if p[0]["hit"] and p[1]["hit"]]

    def timing(rows, key):
        if not rows:
            return None
        require(all(t is not None and a[key] >= t and b[key] >= t for a, b, t in rows))
        return {
            "n": len(rows),
            "serial": median(a[key] - t for a, _, t in rows),
            "batch": median(b[key] - t for _, b, t in rows),
            "delta": median(b[key] - a[key] for a, b, _ in rows),
        }

    return {
        "both": len(both),
        "serial_only": sum(a["hit"] and not b["hit"] for a, b, _ in pairs),
        "batch_only": sum(b["hit"] and not a["hit"] for a, b, _ in pairs),
        "neither": sum(not a["hit"] and not b["hit"] for a, b, _ in pairs),
        "cost_delta": {k: median(b[k] - a[k] for a, b, _ in pairs) for k in COSTS},
        "after_signal_checked_ms": timing(carts, "checked_ms"),
        "after_signal_first_ms": timing(both, "first_ms"),
    }


def group(names, cases, observations):
    chosen = [cases[k] for k in names]
    return {
        "cases": list(names),
        "eligible": sum(r["eligible"] for r in chosen),
        "pairs": {k: paired(chosen, *modes) for k, modes in PAIRS.items()},
        "gate": {m: gate([observations[k][m] for k in names]) for m in MODES},
    }


def report():
    cases = {}
    samples = {}
    for study in (primary, repeat):
        checked = study.report()
        for name, case in checked["cases"].items():
            raw = study.record(name)
            require(name not in cases and study.verify(name, raw) == case)
            cases[name] = case
            samples[name] = {m: sample(raw, case, m) for m in MODES}
    require(list(cases) == [k for names in GROUPS.values() for k in names])
    require(sum(r["eligible"] for r in cases.values()) == 17)
    eligible = tuple(name for name in primary.lab.CASES if cases[name]["eligible"])
    require(len(eligible) == 12)
    return {
        "delta": "batch - serial",
        "deadline_margin_ms": 4400,
        "groups": {k: group(names, cases, samples) for k, names in GROUPS.items()},
        "primary_eligible": group(eligible, cases, samples),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    result = report()
    if parser.parse_args().write:
        RESULT.write_text(json.dumps(result, indent=2) + "\n")
    require(json.loads(RESULT.read_bytes()) == result)
    print(result["primary_eligible"]["pairs"])
