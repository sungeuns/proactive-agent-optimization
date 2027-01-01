"""Bound how early a single receipt can use an existing verification slot."""

import argparse
import json
from unittest.mock import patch

from tools.offerwatch_renew_reserve import reserve

from . import catch_renew_fallback as f

sha, check, encode, ext = f.sha, f.check, f.encode, f.ext
PLAN = f.PLAN.with_name("catch-renew-lead-plan.ko.md")
OUT = f.OUT.with_name("catch-renew-lead.json")
PIN = "92d6346311784f384166bf9bf25de95168790f1d0ebb94407fb52804cb12b5d5"
RESULT = "5251376cc9eeae294c741aa489f34ff00f3f65b37caa1872a25b104a3cf81f4e"


def trace(proof, horizon, period, phase, inbox, lead):
    checked, moved, picked = [], [], []
    last = used = 0
    wake = sorted(set(range(phase, horizon + 1, period)) | inbox.keys())
    for t in wake:
        if t >= len(proof):
            break
        notice = None
        if t in inbox:
            age, stamp = inbox[t]
            notice = (stamp, t - age)
        action = reserve(period, phase, horizon, lead, t, last, used, notice)["action"]
        if action in ("planned", "early"):
            last = t
            checked.append(t)
            if action == "early":
                moved.append(t)
            if proof[t] > used:
                used = proof[t]
                picked.append(t)
    return tuple(checked), tuple(moved), tuple(picked)


def evaluate(traces, period):
    scores = [dict.fromkeys(f.METRICS, 0) for _ in range(period)]
    for (horizon, proof, events, labels, eligible), n in traces.items():
        if not events:
            for row in scores:
                row["checks"] += n * 4 * (len(proof) - 1)
            continue
        for phase in range(1, period + 1):
            base = f.run(proof, horizon, period, phase, {}, "periodic")
            fixed = f.score(base, labels)[0]
            for delays in f.REGIMES["mixed"]:
                inbox = f.arrivals(events, delays)
                for lead, row in enumerate(scores):
                    actual = trace(proof, horizon, period, phase, inbox, lead)
                    if lead == 0:
                        check(actual == base)
                    elif lead == period - 1:
                        check(
                            actual
                            == f.run(proof, horizon, period, phase, inbox, "hybrid")
                        )
                    hits, partial = f.score(actual, labels)
                    check(
                        hits <= eligible
                        and len(actual[0]) <= len(range(phase, horizon + 1, period))
                    )
                    stats = (
                        len(actual[0]),
                        len(actual[1]),
                        len(hits),
                        partial,
                        len(hits - fixed),
                        len(fixed - hits),
                    )
                    for tag, value in zip(f.METRICS, stats, strict=True):
                        row[tag] += value * n
    return scores


def replay():
    saved = f.verify()
    manifest = ext.read()[0]["files"]
    results = {}
    for key, (days, store) in {**ext.GROUPS, "earlier": (saved["schedule"], 0)}.items():
        more = key == "earlier"
        with (
            patch.object(ext, "DATA", f.RAW if more else ext.DATA),
            patch.object(ext, "SCHEDULE", saved["schedule"] if more else ext.SCHEDULE),
        ):
            entries = [ext.plate(day, store) for day in days]
        expected = saved["files"] if more else [r for r in manifest if r["day"] in days]
        check(encode([r for _, _, r in entries]) == encode(expected))
        traces = f.reduced([a for a, _, _ in entries])
        results[key] = {str(p): evaluate(traces, p) for p in f.PERIODS}
    return validate(
        {"plan": sha(PLAN.read_bytes()), "baseline": f.RESULT, "groups": results}
    )


def validate(doc):
    saved = f.verify()["groups"]
    check(
        set(doc) == {"plan", "baseline", "groups"}
        and doc["plan"] == PIN == sha(PLAN.read_bytes())
    )
    check(doc["baseline"] == f.RESULT and doc["groups"].keys() == saved.keys())
    for k, group in doc["groups"].items():
        check(group.keys() == saved[k].keys())
        for p, series in group.items():
            baseline = saved[k][p]
            mixed = baseline["cases"]["mixed"]
            check(
                len(series) == int(p)
                and series[0] == mixed["periodic"]
                and series[-1] == mixed["hybrid"]
            )
            for row in series:
                check(
                    set(row) == set(f.METRICS)
                    and all(type(n) is int and n >= 0 for n in row.values())
                )
                check(row["moved"] <= row["checks"] <= 4 * baseline["allocated"])
                check(row["hit"] == series[0]["hit"] + row["gain"] - row["loss"])
                check(
                    row["gain"] <= 4 * baseline["eligible"] - series[0]["hit"]
                    and row["loss"] <= series[0]["hit"]
                )
                check(
                    row["partial"] <= 4 * baseline["partial_events"]
                    and row["hit"] + row["partial"] <= row["checks"]
                )
    return doc


def verify():
    raw = OUT.read_bytes()
    check(sha(raw) == RESULT)
    doc = validate(json.loads(raw))
    check(encode(doc) == raw)
    return doc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    data = verify()
    if args.replay:
        check(encode(replay()) == encode(data))
    for k, records in data["groups"].items():
        print(k, records["14"][6], records["14"][-1])
