"""Sensitivity to store capacity. This is a queue replay, not a live worker test."""

import heapq
import json
from collections import Counter

from tools import offerwatch_renew_freshgroup_audit as audit

from . import catch_renew_freshgroup as study

MS = study.MS


def arrivals(trial):
    lines = []
    phases = study.plan.stages(trial["scene"], False)
    for j, w in enumerate(trial["waves"]):
        initial = j < len(phases)
        sources = {q["start"]: q for q in w["events"]}
        for row in w["clients"]:
            device, _, _, join, ref = row[:5]
            q = sources[ref]
            duration = (q["end"] - ref + MS - 1) // MS
            base = 0 if initial else study.plan.start_id(device, trial["scene"])
            lines.append(
                (
                    join // MS,
                    "shop",
                    row[12],
                    base,
                    duration,
                    sum(q["trace"][0][3:5]),
                    sum(row[8:10]),
                    700,
                )
            )
    text = [audit.HEADER, *[",".join(map(str, r)) for r in sorted(lines)]]
    return audit.analyze(("\n".join(text) + "\n").encode("ascii"))["models"]


def capacity(wave):
    events = wave["events"]
    assert len(events) == 64
    service = {}
    last = 0
    for q in events:
        start = q["start"]
        work = q["end"] - max(start, last)
        if work <= 0:
            raise ValueError("ambiguous completion order")
        service[start] = (work, q["end"])
        last = q["end"]
    measured = sum(r[7] - wave["start"] < 700 * MS for r in wave["clients"])
    out = Counter(measured=measured, devices=len(wave["clients"]))
    for n in (1, 2, 4, 8, 16, 32, 64):
        available = [0] * n
        for row in sorted(wave["clients"], key=lambda r: r[4]):
            start = row[4]
            duration, actual = service[start]
            end = max(available[0], start) + duration
            heapq.heapreplace(available, end)
            elapsed = end + row[7] - actual - wave["start"]
            out[str(n)] += int(elapsed < 700 * MS)
    return out


def compute(modes=study.PINS):
    forecasts = {}
    for mode in modes:
        trials = study.load(mode)["trials"]
        scenarios = {}
        for row in trials:
            if row["method"] != "alone":
                continue
            models = arrivals(row)
            name = row["scene"]
            actual = {
                r["method"]: sum(len(w["events"]) for w in r["waves"])
                for r in trials
                if r["scene"] == name and r["method"] in study.plan.CORE
            }
            study.same(models["alone"]["reads"], actual["alone"], "input rows")
            scenarios[name] = {
                "predicted": {k: v["reads"] for k, v in models.items()},
                "actual": actual,
            }
            if name == "burst":
                scenarios[name]["workers"] = capacity(row["waves"][-1])
        forecasts[mode] = scenarios
    return forecasts


if __name__ == "__main__":
    print(json.dumps(compute()))
