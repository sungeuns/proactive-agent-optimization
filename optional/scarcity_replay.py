"""Replay per-cart service times as a finite-worker sensitivity test."""

import argparse
import heapq
import json
from pathlib import Path

from tools.scarcity import design

from . import scarcity_check

DEST = Path(__file__).resolve().parents[1] / "results/scarcity-replay.json"
METHODS = ("all", "serial", "three", "rolling", "grow", "short", "sweep")
BATCHES = {
    "short": design(100, 50, 3),
    "sweep": design(100, 50, 3, True),
    "three": [3] * 33 + [1],
    "serial": [1] * 100,
}


def play(durations, first, deadline, method):
    started = 0
    now = 0
    invited = 0

    def row(winner=0):
        return [winner, now if winner else 0, started, invited]

    if method in ("rolling", "grow", "all"):
        work = []
        if method == "all":
            invited = 100
        while True:
            workers = 1 if method == "grow" and started == 0 else 3
            while len(work) < workers and started < 100:
                heapq.heappush(work, (now + durations[started], started + 1))
                started += 1
                if method != "all":
                    invited += 1
            if not work:
                return row()
            now = work[0][0]
            if now >= deadline:
                return row()
            # Complete ties before starting more work.
            while work and work[0][0] == now:
                index = heapq.heappop(work)[1]
                if index >= first:
                    return row(index)
    for size in BATCHES[method]:
        invited += size
        for j in range(0, size, 3):
            take = min(size - j, 3)
            now += max(durations[started : started + take])
            started += take
            if now >= deadline:
                return row()
            if started >= first:
                return row(first)
    return row()


def evaluate():
    report = json.loads(scarcity_check.REPORT.read_text())
    scarcity_check.verify(report)
    rows = report["waves"][0]["fresh"]["rows"]
    times = [x["calls"][-1][2] - x["calls"][0][1] for x in rows]
    return {
        "durations_ms": times,
        "fields": [
            "winner",
            "decision_ms",
            "started_through_decision",
            "invited_through_decision",
        ],
        "cases": {
            str(d): {
                m: [play(times, pos, d, m) for pos in range(1, 102)] for m in METHODS
            }
            for d in (1000, 2000, 5000)
        },
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--write", action="store_true")
    args = p.parse_args()
    data = evaluate()
    if args.write:
        DEST.write_text(json.dumps(data, separators=(",", ":")) + "\n")
    elif json.loads(DEST.read_text()) != data:
        raise SystemExit("Unexpected replay")
    for d, methods in data["cases"].items():
        for m, rows in methods.items():
            print(
                d,
                m,
                sum(bool(w) for w, _, _, _ in rows),
                sum(x[2] for x in rows),
                rows[0],
                rows[7],
                rows[30],
            )
