"""Exploratory one-read mitigation for a late sale. Never tune on replay outcomes."""

import argparse
import json
from collections import defaultdict

from optional.slot_scores import ensure, inspect, predictions
from optional.slots import RESULTS, clock, digest, panel

SCREEN = RESULTS / "slot-wait-screens.json"
REPORT = RESULTS / "slot-wait.json"


def plan():
    rows = []
    guesses = predictions()["qwen3-1.7b/summary"]
    for kind in ("late", "punctual", "early_notice", "late_notice", "over"):
        indices = (28, 29) if kind in ("late", "over") else (4, 8)
        for i in indices:
            source = panel()[i]
            start = source["start"]
            ensure(guesses[i] == clock(start), "Original reading changed")
            # Retain the original two forecasts. Move the seller window, never the forecast.
            offset = {"early_notice": 1, "late_notice": -1}.get(kind, 0)
            rows.append(
                {
                    "id": kind + "-" + source["id"],
                    "start": start + offset,
                    "lag": 350 if kind == "late" else 0,
                    "price": 700001 if kind == "over" else 700000,
                    "due": [start, start + 1],
                }
            )
    return {"lanes": ["at_opening", "at_midpoint"], "cases": rows}


def score(raw):
    frozen = plan()
    ensure(
        raw["virtual"]
        and raw["status"] == "complete"
        and raw["lanes"] == frozen["lanes"]
        and raw["max_gap"] == 100
        and raw["slot_ms"] == 9000
        and raw["setup_exited"] <= raw["worker_ready"] < 0,
        "Invalid observation",
    )
    groups = defaultdict(dict)
    total = unknown = largest = 0
    for i, (case, expected) in enumerate(
        zip(raw["cases"], frozen["cases"], strict=True)
    ):
        ensure(
            all(case[k] == v for k, v in expected.items())
            and case["reverse_ties"] == bool(i % 2)
            and case["start"] * 1000 + case["lag"]
            <= case["activated"]
            < case["deadline"]
            <= case["restored"]
            and case["deadline"] == (case["start"] + 2) * 1000,
            "Wrong seller window",
        )
        group = groups[case["id"].split("-")[0]]
        for lane, job, due in zip(raw["lanes"], case["jobs"], case["due"], strict=True):
            result = inspect(job, case, due)
            total += result["samples"]
            largest = max(largest, result["max_gap"])
            unknown += int(result["unknown"])
            classification = "unknown" if result["unknown"] else result["outcome"]
            ensure((classification == "hit") == result["hit"], "Unverified hit")
            group.setdefault(lane, []).append(classification)
    return {
        "groups": dict(groups),
        "samples": total,
        "largest_gap_ms": largest,
        "unknown": unknown,
        "evidence_sha256": digest(raw),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", action="store_true")
    args = parser.parse_args()
    print(
        json.dumps(
            plan() if args.plan else score(json.loads(SCREEN.read_bytes())), indent=2
        )
    )
