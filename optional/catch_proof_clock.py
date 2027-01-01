"""Matched requests with different evidence about a price change, offline only."""

import json
import sys
from bisect import bisect_right
from itertools import product
from pathlib import Path

from . import catch_proof as p
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

h = p.history
FILE = ROOT / "results/measured/catch-proof-clock.json"
PLAN = ROOT / "research/catch-proof-clock-plan.ko.md"
PLAN_SHA = "ad128fe9eda54fd70bb618c317dc8bef1b569b8ae2606f28b68cc203bc38ddee"
PIN = "ba192488c2f12c47a3dce797033a4bf41f22d9290f370b4c2b6c6c3fc3b89a95"
ARMS = ("file", "changed", "previous", "delta")
SIZES = (2, 7, 13, 25)


def sources():
    raw = Path(__file__).read_bytes()
    line = f'PIN = "{PIN}"'.encode()
    need(raw.count(line) == 1 and digest(PLAN.read_bytes()) == PLAN_SHA)
    return {
        "analysis": digest(raw.replace(line, b'PIN = ""')),
        "prior": p.PIN,
        "plan": PLAN_SHA,
        "inputs": p.sources(),
    }


def blank():
    return {
        name: {
            **p.counts(),
            "false_old": 0,
            "won": 0,
            "lost": 0,
            "bytes": 0,
        }
        for name in ARMS
    }


def packets(rows, visits, verify=False):
    """Use only export states, or replay the complete gap-free delta since registration."""
    samples = []
    latest = {}
    pairs = {}
    sizes = [0, 0, 0, 0]
    before = -1
    synced = []
    wire = [0, 0, 0, 0]
    for now, i in visits:
        at, price = rows[i]
        samples.append((now, price))
        latest[at] = price
        a = len(str(now)) + len(str(price)) + 3
        b = a + len(str(at)) + 1
        c = b
        if i:
            stamp, prior = rows[i - 1]
            pairs[stamp] = prior
            c += len(str(stamp)) + len(str(prior)) + 2
        pairs[at] = price
        edits = rows[before + 1 : i + 1]
        synced.extend(edits)
        d = len(str(now)) + 5
        if edits:
            d += sum(len(str(t)) + len(str(v)) + 4 for t, v in edits) - 1
        before = i
        sizes[0] += a
        sizes[1] += b
        sizes[2] += c
        sizes[3] += d
        if verify:
            values = (
                [now, price],
                [now, price, at],
                [now, price, at, prior, stamp] if i else [now, price, at],
                [now, [[v, t] for t, v in edits]],
            )
            for pos, value in enumerate(values):
                wire[pos] += len(json.dumps(value, separators=(",", ":")).encode())
    need(synced == rows and (not verify or wire == sizes))
    return (samples, sorted(latest.items()), sorted(pairs.items()), synced), sizes


def visit(out, rows, visits, verify=False):
    views, costs = packets(rows, visits, verify)
    now = visits[-1][0]
    high = max(v for _, v in rows)
    bands = {v for _, v in rows if rows[-1][1] <= v < high}
    truth = [(c, p.proof(rows, c)[1]) for c in bands]
    previous = None
    for name, view, size in zip(ARMS, views, costs, strict=True):
        stats = out[name]
        stats["bytes"] += size
        if not truth:
            continue
        errors = set()
        for cap, start in truth:
            answer = p.proof(view, cap)
            if answer is None:
                errors.add("missed")
                continue
            when = answer[1]
            if when != start:
                errors.add("early" if when < start else "late")
                if now - when < p.LIMIT <= now - start:
                    errors.add("false_recent")
                if now - start < p.LIMIT <= now - when:
                    errors.add("false_old")
        for field in errors:
            stats[field] += 1
        right = not errors
        stats["correct"] += right
        stats["won"] += right and previous is False
        stats["lost"] += not right and previous is True
        previous = right


def brute():
    paths = 0
    for values in product(range(1, 4), repeat=7):
        rows = [
            (i * 3600, v) for i, v in enumerate(values) if not i or v != values[i - 1]
        ]
        times = [t for t, _ in rows]
        for step in (1, 2, 3, 6):
            visits = [
                (t, bisect_right(times, t) - 1) for t in range(0, 21601, step * 3600)
            ]
            trial = blank()
            visit(trial, rows, visits, True)
            need(trial["delta"]["correct"] == int(values[-1] < max(values)))
            paths += 1
    return paths


def measure():
    _, panels = h.panels()
    reports = {str(length): {str(n): blank() for n in SIZES} for length in p.HOURS}
    counts = dict.fromkeys(reports, 0)
    active = dict.fromkeys(reports, 0)
    for month in h.STARTS[1:]:
        start = h.start_time(month)
        for raw in panels[month]:
            times = [t for t, _ in raw]
            for hours in p.HOURS:
                key = str(hours)
                for left, _, right in h.timeline(times, start, hours):
                    at, i = left
                    end, j = right
                    rows = list(raw[i : j + 1])
                    if any(not v for _, v in rows):
                        continue
                    counts[key] += 1
                    active[key] += max(v for _, v in rows) > rows[-1][1]
                    visits = [
                        (t, bisect_right(times, t) - i - 1)
                        for t in range(at, end + 1, (end - at) // 24)
                    ]
                    for n in SIZES:
                        visit(reports[key][str(n)], rows, visits[:: 24 // (n - 1)])
    return {
        "sources": sources(),
        "hours": reports,
        "eligible": counts,
        "active": active,
        "checks": brute(),
    }


def check(doc):
    original = p.read()["hours"]
    exact(doc["sources"], sources())
    need(doc["checks"] == 4 * 3**7)
    exact(sorted(doc["hours"]), sorted(original))
    for key, report in doc["hours"].items():
        base = original[key]
        total = doc["active"][key]
        need(
            total == base["source_active"] and doc["eligible"][key] == base["eligible"]
        )
        exact(sorted(report), sorted(map(str, SIZES)))
        for n, arms in report.items():
            h.shape(arms, blank())
            for field, value in base["cadences"][n].items():
                need(arms["file"][field] == value)
            correct = arms["file"]["correct"]
            for name in ARMS:
                rec = arms[name]
                need(rec["correct"] == correct - rec["lost"] + rec["won"])
                correct = rec["correct"]
                need(max(rec["missed"], rec["late"], rec["early"]) <= total - correct)
                need(
                    rec["false_recent"] <= rec["late"]
                    and rec["false_old"] <= rec["early"]
                )
                need(rec["bytes"] > int(n) * base["eligible"])
            need(arms["delta"]["correct"] == total)
            need(
                arms["file"]["missed"]
                == arms["changed"]["missed"]
                >= arms["previous"]["missed"]
            )
            need(
                arms["file"]["bytes"]
                < arms["changed"]["bytes"]
                <= arms["previous"]["bytes"]
            )
    return doc


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw)
    need(raw == canonical(doc) and digest(raw) == PIN)
    return check(doc)


if __name__ == "__main__":
    if sys.argv[1:] == ["--measure"]:
        doc = check(measure())
        with FILE.open("xb") as stream:
            stream.write(canonical(doc))
    else:
        need(sys.argv[1:] in ([], ["--replay"]))
        doc = read()
        if sys.argv[1:]:
            exact(measure(), doc)
    print(doc["checks"], digest(canonical(doc)))
