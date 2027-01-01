"""Preregistered subsecond stress run in a separate local shop."""

import json
import random
import sys
from statistics import median

from . import catch_renew_dropline as trial

live = trial.live
OUT = trial.MAIN.with_name("catch-renew-dropline-stress.json")
PLAN = live.PLAN.with_name("catch-renew-dropline-stress-plan.ko.md")
PIN = "23ba8cb9e154a7cc629d6d692aaa369e88763839bd520858bf6f6e37039bf517"
GAPS = (150, 200, 250, 300, 400, 500)


def design():
    waits = list(GAPS) * 5
    random.Random(34632).shuffle(waits)
    plan = []
    t = 0
    for i, gap in enumerate(waits):
        plan.append((t, (110000, 105000, 100000)[i % 3]))
        plan.append((t + gap, 120000))
        t += gap + 730
    return plan


def capture():
    return live.capture(design(), period=1500) | {"plan": live.digest(PLAN)}


def frozen():
    trial.need(live.digest(OUT) == PIN)
    return json.loads(OUT.read_bytes())


def report(data):
    trial.need(
        data["plan"] == live.digest(PLAN)
        and data["period"] == 1500
        and data["omit"] == 3
    )
    y = trial.score(data, design())
    full = y["modes"]["notice"]
    fs = data["frames"]
    groups = {}
    for n in GAPS:
        rows = [
            r
            for r in data["checks"]
            if r["mode"] == "notice"
            and fs[r["rev"] + 1]["target"] - fs[r["rev"]]["target"] == n
        ]
        durations = [fs[r["rev"] + 1]["begin"] - fs[r["rev"]]["end"] for r in rows]
        trial.need(len(rows) == 5)
        groups[str(n)] = {
            "actual": [min(durations), median(durations), max(durations)],
            "hits": sum(r["entry"] not in full["missed"] for r in rows),
            "reasons": dict(trial.Counter(r["reason"] for r in rows)),
        }
    return {"groups": groups, "summary": y}


if __name__ == "__main__":
    trial.need(sys.argv[1:] in ([], ["--live"]))
    print(json.dumps(report(capture() if sys.argv[1:] else frozen())))
