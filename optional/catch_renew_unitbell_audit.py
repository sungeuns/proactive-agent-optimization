"""Sensitivity to read time, signal loss and treating a positive flag as a cart."""

import sys
from statistics import median

from tools import offerwatch_renew_unitbell_bands as bands
from tools import offerwatch_renew_unitbell_compare as trace

from . import catch_renew_unitbell as live
from .catch_renew_readycast import need, old
from .catch_renew_unitbell_kit import trace as raw_stream

OUT = live.OUT.with_name("catch-renew-unitbell-audit.json")


def ratio(rows, base, second):
    left = [r["lanes"][base] for r in rows]
    right = [r["lanes"][second] for r in rows]

    def total(obs, key):
        return sum(r[key] for r in obs)

    need(all(0 <= r["lastUs"] <= r["blankUs"] <= r["outerUs"] for r in left + right))
    bottom = total(right, "lastUs")
    return {
        "lowerHundredths": 100 * total(left, "lastUs") // total(right, "outerUs"),
        "upperHundredths": (100 * total(left, "outerUs") + bottom - 1) // bottom
        if bottom
        else None,
        "faster": sum(
            b["blankUs"] < a["blankUs"] for a, b in zip(left, right, strict=True)
        ),
        "clearlyFaster": sum(
            b["outerUs"] < a["lastUs"] for a, b in zip(left, right, strict=True)
        ),
        "pairedMedianUs": median(
            a["blankUs"] - b["blankUs"] for a, b in zip(left, right, strict=True)
        ),
    }


def report():
    data = live.report()
    cases = data["size"]["observed"]
    trials = data["backup"]["observed"]
    grid = {(r["queue"], r["lag"], r["lost"]) for r in trials}
    need(len(grid) == 24 and len(trials) == 48)
    for q, lag, lost in grid:
        need(
            sorted(
                r["held"]
                for r in trials
                if (r["queue"], r["lag"], r["lost"]) == (q, lag, lost)
            )
            == [2, 3]
        )
    effects = {}
    for key, group in (
        ("all", trials),
        ("noQueue", [r for r in trials if not r["queue"]]),
        ("queue", [r for r in trials if r["queue"]]),
        ("noneLost", [r for r in trials if r["lost"] == "none"]),
        ("oneLost", [r for r in trials if r["lost"] in ("pulse", "witness")]),
        ("bothLost", [r for r in trials if r["lost"] == "both"]),
    ):
        effects[key] = {
            "n": len(group),
            "vsDual": [ratio(group, i, 3) for i in range(3)],
        }
    # Retrospective screen sensitivity: no time credited before a real opening.
    thresholds = {
        str(t): {
            "new": [
                sum(not x["premature"] and x["validMs"] >= t for x in lane)
                for lane in zip(*(r["lanes"] for r in cases), strict=True)
            ],
            "overlap": [
                sum(x["validMs"] >= t for x in lane)
                for lane in zip(*(r["lanes"] for r in cases), strict=True)
            ],
            "stopTrial": [
                sum(x["validMs"] >= t for x in lane)
                for lane in zip(*(r["lanes"] for r in trials), strict=True)
            ],
        }
        for t in (100, 500, 800, 1000)
    }
    return {
        "comparisons": effects,
        "thresholds": thresholds,
        "bands": bands.analyze(trace.parse(raw_stream()), 2, 196000),
    }


if __name__ == "__main__":
    data = report()
    raw = old.lab.canonical(data)
    if sys.argv[1:] == ["--write"]:
        with OUT.open("xb") as f:
            f.write(raw)
    need(OUT.read_bytes() == raw)
    print(data["thresholds"])
    for k, v in data["comparisons"].items():
        print(k, v["n"], v["vsDual"][0])
