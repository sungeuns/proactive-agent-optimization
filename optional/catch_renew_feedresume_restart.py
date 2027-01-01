"""Pair of clean persistent Chromium launches for each replayed interruption."""

import json
import subprocess
import tempfile
import time
from pathlib import Path

from . import catch_renew_feedresume as study
from .catch_renew_feedresume import HERE, need, plug, qp

JS = Path(__file__).with_suffix(".cjs")
DATA = study.DATA.with_name("catch-renew-feedresume-restart.json")
ARMS = ("memory", "before", "after")
STOPS = ("write", "paint", "finish")
ORIGIN = "6969d9ee73d32df7622f3713d5d51d3bf9c4619835bc5289d27eeb7a1338204a"


def tasks():
    raw = study.DATA.read_bytes()
    need(plug.sha(raw) == ORIGIN)
    source = [r for r in json.loads(raw)["trials"] if r["cut"] == "painted"]
    need(len(source) == 6)
    return [
        {
            "stop": stop,
            "route": r["route"],
            "initial": r["lost"]["cards"]["retry"],
            "recovery": r["back"]["cards"].get("retry"),
        }
        for _ in range(2)
        for stop in STOPS
        for r in source
    ]


def capture():
    HERE.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=HERE) as temp:
        proc = subprocess.run(
            ["node", str(JS)],
            cwd=temp,
            input=qp.encode(tasks()),
            stdout=subprocess.PIPE,
            check=True,
            timeout=200,
        )
        return {
            "runs": json.loads(proc.stdout),
            "source": ORIGIN,
            "script": plug.sha(JS.read_bytes()),
        }


def keep():
    raw = qp.encode(capture()) + b"\n"
    path = HERE / ("restart-" + str(time.time_ns()) + ".json")
    with path.open("xb") as f:
        f.write(raw)
    print(path.name, plug.sha(raw), flush=True)


PIN = "7c7de55455699b7318ebd73a330f08ce723db44859f7040a419296d8d469593a"


def frozen():
    raw = DATA.read_bytes()
    need(plug.sha(raw) == PIN)
    return json.loads(raw)


def score(data):
    need(data["source"] == ORIGIN and data["script"] == plug.sha(JS.read_bytes()))
    stats = {
        k: {
            "total": 0,
            "possible": 0,
            "arms": {
                a: {"hits": 0, "duplicate": 0, "late": 0, "wrong": 0} for a in ARMS
            },
        }
        for k in STOPS
    }
    previous = 0
    for task, trial in zip(tasks(), data["runs"], strict=True):
        need(len(trial) == 2)
        stop = task["stop"]
        group = stats[stop]
        seen = {k: set() for k in ARMS}
        all_ids = set()
        possible = set()
        stored = dict.fromkeys(ARMS, 0)
        for part, phase, card in zip(
            trial, [stop, "finish"], [task["initial"], task["recovery"]], strict=True
        ):
            need(part["card"] == card and part["phase"] == phase)
            state = part["state"]
            need(
                previous
                <= part["start"]
                <= state["ready"]
                <= state["ack"]
                <= part["end"]
            )
            need(state["was"] == stored and state["foreground"] == "visible")
            previous = part["end"]
            expected = set()
            if card:
                entry = card["entry"]
                all_ids.add(entry)
                if phase != "write":
                    possible.add(entry)
                    expected = {k for k in ARMS if stored[k] != entry}
                stored["before"] = entry
                if "after" in state["visible"] and phase == "finish":
                    stored["after"] = entry
            need(state["kept"] == stored and state["visible"].keys() <= expected)
            for k, v in state["visible"].items():
                stats_arm = group["arms"][k]
                if v != card["amount"]:
                    stats_arm["wrong"] += 1
                elif state["ack"] - part["start"] >= 2000:
                    stats_arm["late"] += 1
                elif card["entry"] in seen[k]:
                    stats_arm["duplicate"] += 1
                else:
                    stats_arm["hits"] += 1
                    seen[k].add(card["entry"])
        group["total"] += len(all_ids)
        group["possible"] += len(possible)
    return stats


def summary(data):
    return {
        k: [v["total"], v["possible"], *[list(v["arms"][a].values()) for a in ARMS]]
        for k, v in score(data).items()
    }


if __name__ == "__main__":
    import sys

    need(sys.argv[1:] in ([], ["--live"]))
    print(json.dumps(summary(capture() if sys.argv[1:] else frozen())))
