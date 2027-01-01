"""Replay both policies using the captured carts. No Woo or OpenClaw required."""

import json
import runpy
import tempfile
from collections import Counter
from pathlib import Path

from tools import offerwatch_renew_choice as agent

from . import catch_renew_choice_host as host
from .catch_renew_choice_records import sessions
from .catch_renew_shelfstart_woo import check, same

ROOT = host.ROOT
EXAMPLE = ROOT / "examples/renew-choice/demo.py"
GOALS = ("save", "return")


def score(expected, actual):
    def first(events):
        flat = [(v, i) for i, keys in enumerate(events) for v in keys]
        check(len(dict(flat)) == len(flat), "repeated confirmation")
        return dict(flat)

    oracle = first(expected)
    seen = first(actual)
    table = Counter()
    for k in oracle.keys() | seen.keys():
        if k not in oracle:
            table["unrequested"] += 1
        elif k not in seen:
            table["missed"] += 1
        elif seen[k] == oracle[k]:
            table["correct"] += 1
        elif seen[k] < oracle[k]:
            table["early"] += 1
        else:
            table["late"] += 1
    return table


def compute():
    play = runpy.run_path(str(EXAMPLE))["play"]
    trace = host.verify(json.loads(host.OUT.read_bytes()))["steps"]
    results = {
        g: {"matched": Counter(), "swapped": Counter(), "held": 0} for g in GOALS
    }
    with tempfile.TemporaryDirectory() as folder:
        for i, s in enumerate(sessions()):
            by_goal = {
                g: play(agent.update, s, g, Path(folder) / f"{i}-{g}") for g in GOALS
            }
            if i == 0:
                same(
                    trace,
                    [r for steps in zip(*by_goal.values(), strict=True) for r in steps],
                    "OpenClaw differs",
                )
            for g, steps in by_goal.items():
                report = results[g]
                check(all("OW-H" not in r["candidates"] for r in steps), "revoked")
                for mode, group in [
                    ("matched", steps),
                    ("swapped", by_goal[GOALS[1 - GOALS.index(g)]]),
                ]:
                    report[mode].update(
                        score(s["oracle"][g], [r["confirmed"] for r in group])
                    )
                report["held"] += sum(len(r["held"]) for r in steps)
    return results


if __name__ == "__main__":
    print(json.dumps(compute(), sort_keys=True))
