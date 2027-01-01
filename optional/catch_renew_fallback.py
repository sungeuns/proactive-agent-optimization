"""Replay moving one existing visit forward, with and without an age cutoff."""

import argparse
import json
from collections import Counter
from unittest.mock import patch

from . import catch_renew_external as ext

check, encode, sha = ext.check, ext.encode, ext.sha
ROOT = ext.ROOT
PLAN = ROOT / "research/catch-renew-fallback-plan.ko.md"
FUTURE = ROOT / "research/catch-renew-future-plan.ko.md"
RAW = ROOT / "artifacts/renew-future"
OUT = ext.OUTPUT.with_name("catch-renew-fallback.json")
PIN = "89674bb9fe52a33245ddf5acbcb9f3def08966298937cb07d673b97daa0ccea4"
SCHEDULE = "3265524cc4ea7a561a1b39e572c7f66b1429eb2ec2b3274dd93511498848db4d"
RESULT = "8543722566a0b9350b76e8d14d1d0ef320b72ab5e97c46f2b9d7e472555c45ab"
PERIODS = (7, 14)
METHODS = ("periodic", "signal", "hybrid", "unbounded")
CYCLE = (0, 1, 4, None)
REGIMES = {
    **{str(k): [(k,)] for k in range(5)},
    "lost": [(None,)],
    "mixed": [CYCLE[k:] + CYCLE[:k] for k in range(4)],
}
METRICS = ("checks", "moved", "hit", "partial", "gain", "loss")


def public(values):
    """One forward scan. Each regular-price observation can trigger once."""
    stamp = sent = 0
    proof = [0]
    events = []
    for i, value in enumerate(values[1:], 1):
        if not value:
            break
        if value < 0:
            stamp = i
        current = stamp if stamp and 0 < value < -values[stamp] else 0
        proof.append(current)
        if current > sent:
            sent = current
            events.append((i, sent))
    return tuple(proof), tuple(events)


def arrivals(events, delays):
    """A later-issued notice supersedes an earlier one arriving on the same plate."""
    inbox = {}
    for j, (issue, stamp) in enumerate(events):
        delay = delays[j % len(delays)]
        if delay is not None:
            inbox[issue + delay] = (delay, stamp)
    return inbox


def run(proof, horizon, period, phase, inbox, method):
    checks, moved, selected = [], [], []
    used = 0
    last_due = 0
    if method == "signal":
        budget = len(range(phase, horizon + 1, period))
        for t in sorted(inbox):
            if len(checks) == budget or t >= len(proof):
                break
            checks.append(t)
            if proof[t] == inbox[t][1] and proof[t] > used:
                used = proof[t]
                selected.append(t)
    else:
        for due in range(phase, horizon + 1, period):
            if last_due + 1 >= len(proof):
                break
            t = due
            if method != "periodic" and inbox:
                for now in range(last_due + 1, min(due, len(proof))):
                    if now in inbox:
                        age, witness = inbox[now]
                        if witness > used and (method == "unbounded" or age <= 2):
                            t = now
                            moved.append(t)
                            break
            if t >= len(proof):
                break
            checks.append(t)
            if proof[t] > used:
                used = proof[t]
                selected.append(t)
            last_due = due
    return tuple(checks), tuple(moved), tuple(selected)


def simulate(values, horizon, period, phase, delays, method):
    check(
        method in METHODS
        and len(values) > 0
        and values[0] > 0
        and all(
            type(v) is int and (v or i == len(values) - 1) for i, v in enumerate(values)
        )
        and type(horizon) is int
        and horizon >= len(values) - 1
        and (horizon == len(values) - 1 or values[-1] == 0)
        and type(period) is int
        and type(phase) is int
        and 1 <= phase <= period
        and delays
        and all(d is None or type(d) is int and d >= 0 for d in delays)
    )
    proof, events = public(values)
    return run(proof, horizon, period, phase, arrivals(events, delays), method)


def paths(panels):
    """Collapse identical traces, retaining multiplicity and the full planned horizon."""
    active = {}
    for p, rows in enumerate(panels):
        for key, (_, values) in active.items():
            if values[-1]:
                values.append(rows.get(key, 0))
        for key, value in rows.items():
            if value > 0 and key not in active:
                active[key] = (p, [value])
    return Counter((len(panels) - p - 1, tuple(v)) for p, v in active.values())


def score(trace, labels):
    selected = trace[2]
    tags = [labels[t] for t in selected]
    hits = frozenset(n for n in tags if n > 0)
    partial = tags.count(-1)
    check(len(hits) + partial == len(tags))
    return hits, partial


def series(traces, period):
    data = {
        mode: {method: dict.fromkeys(METRICS, 0) for method in METHODS}
        for mode in REGIMES
    }
    total = dict.fromkeys(("eligible", "allocated", "profiles", "partial_events"), 0)
    for (horizon, proof, events, labels, eligible), freq in traces.items():
        total["profiles"] += freq
        total["allocated"] += horizon * freq
        total["eligible"] += len(eligible) * period * freq
        total["partial_events"] += (len(events) - len(eligible)) * period * freq
        if not events:
            check(not eligible)
            for mode, schedules in REGIMES.items():
                for method in ("periodic", "hybrid", "unbounded"):
                    data[mode][method]["checks"] += (
                        (len(proof) - 1) * freq * len(schedules)
                    )
            continue
        for phase in range(1, period + 1):
            base = run(proof, horizon, period, phase, {}, "periodic")
            hits = score(base, labels)[0]
            budget = len(range(phase, horizon + 1, period))
            for mode, schedules in REGIMES.items():
                for delays in schedules:
                    inbox = arrivals(events, delays)
                    for method in METHODS:
                        result = (
                            base
                            if method == "periodic"
                            else run(proof, horizon, period, phase, inbox, method)
                        )
                        checks, moved, _ = result
                        check(len(checks) <= budget)
                        got, partial = score(result, labels)
                        check(got <= eligible)
                        row = data[mode][method]
                        for name, n in zip(
                            METRICS,
                            (
                                len(checks),
                                len(moved),
                                len(got),
                                partial,
                                len(got - hits),
                                len(hits - got),
                            ),
                            strict=True,
                        ):
                            row[name] += n * freq
    return {**total, "cases": data}


def reduced(panels):
    # Cases depend only on positions of current proofs and observed closure.
    traces = Counter()
    for (horizon, values), freq in paths(panels).items():
        proof, events = public(values)
        _, labels, eligible, _ = ext.cadence.reference(values, Counter())
        check(len(proof) == len(labels))
        check({labels[i] for i, _ in events if labels[i] > 0} == eligible)
        traces[horizon, proof, events, tuple(labels), frozenset(eligible)] += freq
    return traces


def group(panels):
    traces = reduced(panels)
    return {str(k): series(traces, k) for k in PERIODS}


FUTURE_PIN = "1aa56b69d073c5883cd12f7911878c611137eb7b963c74677668d8ec01d51d94"
BLOBS = "93c25b95fbd79bc9a2d47693b1cc9dfdcbeb35fbc61f2baaa9f9799e16ea0b55"


def sources():
    return {
        "plan": sha(PLAN.read_bytes()),
        "data_plan": sha(FUTURE.read_bytes()),
        "previous": ext.RESULT_SHA,
        "previous_inputs": ext.INPUT_SHA,
    }


def replay():
    manifest, _ = ext.read()
    groups = {}
    files = []
    for name, (days, store) in ext.GROUPS.items():
        entries = [ext.plate(day, store) for day in days]
        files.extend(r for _, _, r in entries)
        groups[name] = group([a for a, _, _ in entries])
    check(encode(files) == encode(manifest["files"]))
    schedule = json.loads((RAW / "schedule.json").read_bytes())
    check(sha(encode(schedule)) == SCHEDULE and list(schedule) == sorted(schedule))
    with patch.object(ext, "SCHEDULE", schedule), patch.object(ext, "DATA", RAW):
        check(
            sha(b"".join((RAW / ext.source(day)[1]).read_bytes() for day in schedule))
            == BLOBS
        )
        entries = [ext.plate(day, 0) for day in schedule]
    groups["earlier"] = group([a for a, _, _ in entries])
    return validate(
        {
            "sources": sources(),
            "groups": groups,
            "schedule": schedule,
            "files": [r for _, _, r in entries],
            "blobs": BLOBS,
        }
    )


def validate_group(result, period, prior):
    check(
        set(result) == {"profiles", "eligible", "partial_events", "allocated", "cases"}
    )
    check(
        all(
            type(result[key]) is int and result[key] >= 0
            for key in result
            if key != "cases"
        )
    )
    check(result["eligible"] % period == result["partial_events"] % period == 0)
    data = result["cases"]
    check(data.keys() == REGIMES.keys())
    base = data["lost"]["periodic"]
    for mode, schedules in REGIMES.items():
        n = len(schedules)
        cases = data[mode]
        check(set(cases) == set(METHODS))
        check(cases["periodic"] == {k: v * n for k, v in base.items()})
        for method, row in cases.items():
            check(set(row) == set(METRICS))
            check(all(type(v) is int and v >= 0 for v in row.values()))
            check(row["checks"] <= n * result["allocated"])
            check(row["moved"] <= row["checks"])
            check(row["hit"] + row["partial"] <= row["checks"])
            check(row["partial"] <= n * result["partial_events"])
            check(row["loss"] <= n * base["hit"])
            check(row["gain"] <= n * (result["eligible"] - base["hit"]))
            check(row["hit"] == n * base["hit"] + row["gain"] - row["loss"])
            if method == "periodic":
                check(row["gain"] == row["loss"] == row["moved"] == 0)
            if method == "signal":
                check(row["moved"] == 0)
        if mode in ("lost", "3", "4"):
            check(cases["hybrid"] == base)
        else:
            if mode != "mixed":
                check(cases["hybrid"] == cases["unbounded"])
    check(data["lost"]["unbounded"] == base)
    check(data["lost"]["signal"]["checks"] == 0)
    if prior is not None:
        previous = prior["base"]
        check(result["eligible"] == previous["eligible"])
        check(result["allocated"] == previous["allocated"])
        check(result["partial_events"] == previous["partial"])
        for k in ("hit", "partial", "checks"):
            check(base[k] == previous["periodic_" + k])
        for k in ("0", "1", "2", "4"):
            for metric in ("hit", "checks", "lost", "gained", "partial_hit"):
                field = {
                    "gained": "gain",
                    "lost": "loss",
                    "partial_hit": "partial",
                }.get(metric, metric)
                check(data[k]["signal"][field] == prior["delays"]["p" + k][metric])


def validate(doc):
    _, baseline = ext.read()
    check(doc.keys() == {"sources", "groups", "schedule", "files", "blobs"})
    check(doc["sources"] == sources() and doc["blobs"] == BLOBS)
    check(doc["sources"]["plan"] == PIN and doc["sources"]["data_plan"] == FUTURE_PIN)
    schedule = doc["schedule"]
    check(
        len(schedule) == len(doc["files"]) == 36 and sha(encode(schedule)) == SCHEDULE
    )
    check(set(schedule).isdisjoint(ext.LATER))
    with patch.object(ext, "SCHEDULE", schedule):
        for day, rec in zip(sorted(schedule), doc["files"], strict=True):
            check(rec["day"] == day and (rec["url"], rec["file"]) == ext.source(day))
            check(rec["length"] == ext.RANGE and len(rec["sha256"]) == 64)
            check(0 <= rec["used"] <= rec["rows"] == sum(rec["classes"].values()))
            check(rec["tail"] in {"other", "empty", "target"})
            check(
                rec["start"]
                == rec["end"]
                == int(ext.datetime.fromisoformat(schedule[day]).timestamp())
            )
    check(set(doc["groups"]) == {*ext.GROUPS, "earlier"})
    for k, series_data in doc["groups"].items():
        check(set(series_data) == {str(p) for p in PERIODS})
        for p in PERIODS:
            previous = (
                baseline["groups"][k]["strict"]["signal"]["cases"][str(p)]
                if k in ext.GROUPS
                else None
            )
            validate_group(series_data[str(p)], p, previous)
        a, b = (series_data[str(p)] for p in PERIODS)
        check(
            a["eligible"] * 2 == b["eligible"]
            and a["partial_events"] * 2 == b["partial_events"]
        )
        check(a["allocated"] == b["allocated"] and a["profiles"] == b["profiles"])
        check(
            a["cases"]["lost"]["periodic"]["checks"]
            == b["cases"]["lost"]["periodic"]["checks"]
        )
    return doc


def verify():
    raw = OUT.read_bytes()
    check(sha(raw) == RESULT)
    data = validate(json.loads(raw))
    check(encode(data) == raw)
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    doc = verify()
    if args.replay:
        check(encode(replay()) == encode(doc))
    for name, runs in doc["groups"].items():
        for p, summary in runs.items():
            print(name, p, 4 * summary["eligible"], summary["cases"]["mixed"])
