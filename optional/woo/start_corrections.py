"""Rotate traces with and without a revised public time. Input is local lab data only."""

import json
import subprocess
import sys
from pathlib import Path

from .blind import ms
from .fresh_buyer import KEYS, emit
from .prices import require
from .probe import ROOT
from .start_reader import plan
from .start_trial import pages

REPORT = ROOT / "results/woo-start-corrections.json"
LANES = ("first", "wider", "time", "offer", "last", "ordered", "pull", "signal")
CASES = tuple(("shift", True, 7, x) for x in (7, 3, 11, 5, 9)) + (
    ("lost", True, 7, 3),
    ("lost", True, 7, 11),
    ("shipping", True, 7, 5),
    ("revoked", True, 7, 9),
)


def choose(key, entries, origin):
    if key == "h":
        return []
    if key in "ab":
        raw = entries[0][1]
    elif key == "f":
        number, raw = entries[0]
        for revision, body in entries[1:]:
            if revision > number:
                number, raw = revision, body
    else:
        raw = entries[-1][1]
    times = plan("a" if key in "cd" else "g", raw, origin)
    if key == "b":
        times[1] += 2000
    return times


def save(folder):
    envelope = json.loads(input())
    origin = envelope["origin"]
    stage = envelope["stage"]
    chosen = {}
    for k in KEYS:
        state = folder / k / "bulletins.json"
        updates = envelope["updates"][k]
        if stage == 1:
            previous = []
        else:
            previous = json.loads(state.read_bytes())
        entries = previous + updates
        chosen[k] = choose(k, entries, origin)
        state.write_text(json.dumps(entries))
        (folder / k / "lookups.json").write_text(
            json.dumps({"origin": origin, "times": chosen[k]})
        )
    emit(chosen)


def snapshots(first, second, lost):
    series = [{}, {}]
    for k in KEYS:
        column = {"c": "e", "d": "d", "h": "h"}.get(k, "g")
        old = [1, first[column]]
        new = [2, second[column]]
        series[0][k] = [old] if k != "h" else []
        series[1][k] = [new] if k == "g" or (k in "cdef" and not lost) else []
        if k in "ef":
            series[1][k].append(old)
    return series


def revise(ask, tmp, spec, origin, price):
    case, ko, ad, actual = spec
    command = [sys.executable, "-B", "-m", "optional.woo.start_corrections", tmp]
    moments = []
    documents = []
    for i, count in enumerate((ad, actual), 1):
        ts = origin + count
        saved = ask("discovery", op="schedule", first=ts, end=ts + 4, price=price)
        require(saved == {"alarm": ts, "end": ts + 4}, "Failed rescheduling")
        made = ms()
        snapshot = ask("discovery", op="snapshot")
        sources = pages(snapshot, ts, origin, ko)
        documents.append(sources)
        updates = snapshots(documents[0], documents[-1], case == "lost")[i - 1]
        request = {"stage": i, "origin": origin, "updates": updates}
        schedule = json.loads(
            subprocess.check_output(
                command, input=json.dumps(request).encode(), cwd=ROOT, timeout=10
            )
        )
        moments.append(
            {"saved": made, "planned": ms(), "checks": schedule, "source": snapshot}
        )
    return moments


if __name__ == "__main__":
    save(Path(sys.argv[1]))
