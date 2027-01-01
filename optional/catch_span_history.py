"""Two reads, all private limits, an expiring maximum and a delayed consumer."""

import json
import sys
from itertools import pairwise, product
from pathlib import Path

from . import catch_detour_history as history
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

PLAN = ROOT / "research/catch-span-history-plan.ko.md"
FILE = ROOT / "results/measured/catch-span-history.json"
PLAN_SHA = "aeccb56193853702220d34cafb3b4000ed46ea1f54b424c5fa7469f99fddb7b0"
PIN = "e4d695b858b821f13865c9f776aeaf96876728a149a2936db04aa69fcf9b141c"
WINDOW = 10800
HOURS = (72, 144)
DELAYS = (0, 15, 60)
ARMS = ("file", "changed", "previous", "peak", "steps", "delta")


def sources():
    raw = Path(__file__).read_bytes()
    line = f'PIN = "{PIN}"'.encode()
    need(raw.count(line) == 1 and digest(PLAN.read_bytes()) == PLAN_SHA)
    return {
        "analysis": digest(raw.replace(line, b'PIN = ""')),
        "plan": PLAN_SHA,
        "panel": history.sources(),
        "panel_code": digest(Path(history.__file__).read_bytes()),
    }


def send(rows, left, right):
    """Clock units are seconds. Send only what the merchant can know by right."""
    first_at, first = rows[0]
    last_at, current = rows[-1]
    extra = [rows[-2][1], rows[-2][0]] if len(rows) > 1 else []
    top = max(
        ((v, t) for (_, v), (t, _) in pairwise(rows) if t > right - WINDOW),
        default=(0, 0),
    )
    best = list(top) if top[0] > current else []
    levels = []
    high = current
    for i in range(len(rows) - 1, 0, -1):
        when = rows[i][0]
        if when <= right - WINDOW:
            break
        if rows[i - 1][1] > high:
            high = rows[i - 1][1]
            levels.append([high, when])
    need(best == (levels[-1] if levels else []))
    return {
        "file": [[left, first], [right, current]],
        "changed": [[left, first, first_at], [right, current, last_at]],
        "previous": [[left, first, first_at], [right, current, last_at, *extra]],
        "peak": [[left, first], [right, current, *best]],
        "steps": [
            [left, first],
            [right, current, *[v for pair in levels for v in pair]],
        ],
        "delta": [[left, [[first, first_at]]], [right, [[v, t] for t, v in rows[1:]]]],
    }


def receive(name, messages, cap):
    """The client knows only its own limit and the two public messages."""
    initial, last = messages
    if name in ("peak", "steps"):
        if last[1] <= cap:
            for i in range(2, len(last), 2):
                if last[i] > cap:
                    return last[i + 1]
        return None
    if name == "delta":
        states = initial[1] + last[1]
    elif name == "file":
        states = [[initial[1], initial[0]], [last[1], last[0]]]
    else:
        states = [initial[1:3]]
        if len(last) == 5:
            states.append(last[3:5])
        states.append(last[1:3])
    next_at = None
    for amount, stamp in reversed(states):
        if amount > cap:
            return next_at
        next_at = stamp
    return None


def oracle(rows, cap):
    entered = None
    for (_, before), (at, after) in pairwise(rows):
        if after > cap:
            entered = None
        elif before > cap:
            entered = at
    return entered


def blank():
    return {
        "eligible": 0,
        "held": 0,
        "bands": 0,
        "levels": 0,
        "multi": 0,
        "bytes": {a: {"all": 0, "active": 0, "return": 0} for a in ARMS},
        "delay": {
            str(d): {
                "active": 0,
                "scores": {
                    a: {"fp": 0, "fn": 0, "correct": 0, "active_correct": 0}
                    for a in ARMS
                },
            }
            for d in DELAYS
        },
    }


def score(out, rows, left, right):
    out["eligible"] += 1
    packets = send(rows, left, right)
    counts = (len(packets["steps"][1]) - 2) // 2
    out["levels"] += counts
    out["multi"] += counts > 1
    caps = {1, *(v for _, v in rows)}
    out["bands"] += len(caps)
    keys = list(caps)
    expected = [oracle(rows, c) for c in keys]
    truth = {
        d: {
            i
            for i, t in enumerate(expected)
            if t is not None and right + 60 * d - t < WINDOW
        }
        for d in DELAYS
    }
    for d, good in truth.items():
        out["delay"][str(d)]["active"] += bool(good)
    need(bool(counts) == bool(truth[0]))
    for name, messages in packets.items():
        # Compact numeric JSON. Count the two bodies without their test envelope.
        size = out["bytes"][name]
        wire = json.dumps(messages, separators=(",", ":"))
        size["all"] += len(wire) - 3
        if truth[0]:
            size["active"] += len(wire) - 3
            size["return"] += len(json.dumps(messages[1], separators=(",", ":")))
        received = json.loads(wire)
        answers = [receive(name, received, c) for c in keys]
        for d, good in truth.items():
            got = {
                i
                for i, t in enumerate(answers)
                if t is not None and right + 60 * d - t < WINDOW
            }
            if name in ("steps", "delta"):
                need(got == good)
            if name == "peak":
                need(got <= good and (d or got == good))
            stats = out["delay"][str(d)]["scores"][name]
            stats["fp"] += bool(got - good)
            stats["fn"] += bool(good - got)
            stats["correct"] += got == good
            stats["active_correct"] += bool(good) and got == good


def synthetic():
    # Include departures exactly 180, 165 and 120 minutes before the return.
    times = (0, 1800, 2700, 5400, 9000, 11700, 12600)
    paths = limits = 0
    losses = dict.fromkeys(map(str, DELAYS), 0)
    for seq in product((1, 2, 3), repeat=len(times)):
        paths += 1
        rows = [
            (t, v)
            for i, (t, v) in enumerate(zip(times, seq))
            if not i or v != seq[i - 1]
        ]
        packets = send(rows, times[0], times[-1])
        for cap in range(1, 4):
            start = oracle(rows, cap)
            peak = receive("peak", packets["peak"], cap)
            steps = receive("steps", packets["steps"], cap)
            need(receive("delta", packets["delta"], cap) == start)
            for d in DELAYS:
                oldest = times[-1] + 60 * d - WINDOW
                want = start is not None and start > oldest
                got = peak is not None and peak > oldest
                need((steps is not None and steps > oldest) == want)
                need(not got or (want and peak <= start))
                losses[str(d)] += int(want and not got)
                limits += 1
    need(losses["0"] == 0 and min(losses["15"], losses["60"]) > 0)
    tied = send([(0, 3), (2700, 2), (5400, 3), (9000, 1)], 0, 12600)
    need(tied["peak"][1] == [12600, 1, 3, 9000])
    return {"paths": paths, "checks": limits, "missed": losses}


def measure():
    _, panels = history.panels()
    data = {str(h): blank() for h in HOURS}
    for month in history.STARTS[1:]:
        start = history.start_time(month)
        for raw in panels[month]:
            times = [t for t, _ in raw]
            for duration in HOURS:
                out = data[str(duration)]
                for (left, i), _, (right, j) in history.timeline(
                    times, start, duration
                ):
                    rows = raw[i : j + 1]
                    if any(not p for _, p in rows):
                        out["held"] += 1
                        continue
                    score(out, rows, left, right)
    return {"hours": data, "checks": synthetic(), "sources": sources()}


def check(doc):
    exact(doc["sources"], sources())
    exact(doc["checks"], synthetic())
    exact(sorted(doc["hours"]), sorted(map(str, HOURS)))
    for panel in doc["hours"].values():
        history.shape(panel, blank())
        total = panel["eligible"]
        need(total + panel["held"] == 68812 and panel["bands"] >= total)
        active = panel["delay"]["0"]["active"]
        need(active + panel["multi"] <= panel["levels"])
        counts = panel["bytes"]
        need(counts["peak"]["all"] <= counts["steps"]["all"])
        for row in counts.values():
            need(0 < row["return"] < row["active"] <= row["all"])
        for d in DELAYS:
            result = panel["delay"][str(d)]
            need(result["active"] <= active)
            active = result["active"]
            for arm, s in result["scores"].items():
                need(max(s["fp"], s["fn"]) <= total - s["correct"] <= s["fp"] + s["fn"])
                need(s["active_correct"] <= min(active, s["correct"]))
                need(active - s["active_correct"] <= total - s["correct"])
                if arm in ("steps", "delta") or (arm == "peak" and not d):
                    need(s["correct"] == total)
                if arm == "peak":
                    need(s["fp"] == 0 and s["fn"] <= panel["multi"])
    return doc


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw)
    need(raw == canonical(doc) and digest(raw) == PIN)
    return check(doc)


if __name__ == "__main__":
    if sys.argv[1:] == ["--measure"]:
        doc = check(measure())
        with FILE.open("xb") as f:
            f.write(canonical(doc))
    else:
        need(sys.argv[1:] in ([], ["--replay"]))
        doc = read()
        if sys.argv[1:]:
            exact(measure(), doc)
    print(doc["checks"], digest(canonical(doc)))
