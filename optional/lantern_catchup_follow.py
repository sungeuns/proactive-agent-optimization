"""Reconcile the second timed run and compare all controls with the original run."""

import argparse
from pathlib import Path

from . import lantern_catchup_cost as cost
from . import lantern_catchup_guard as guard
from . import lantern_catchup_trial as trial

FILE = trial.FILE.with_name("lantern-catchup-guard.json")
PIN = "fd732b3f73517bced24c030f6cbd89914662837fb51c1265ac07cea56e329973"


def load(path=None):
    if path is None:
        trial.exact(trial.base.digest(FILE.read_bytes()), PIN)
    return trial.load(path or FILE)


def results(doc):
    with guard.enabled():
        scores = trial.verify(doc, guarded=True)
    actual, _ = cost.totals(doc, publish=guard.issue)
    return scores, actual


def compare(first, second):
    orig = trial.verify(first)
    scores, actual = results(second)
    initial = first["cases"][0]
    check = second["cases"][0]
    trial.exact(initial["bootstrap"], check["bootstrap"])
    for t, (a, b) in enumerate(zip(initial["stages"], check["stages"], strict=True)):
        trial.exact(
            [a["branch"], a["control"][1], a["after"][1]],
            [b["branch"], b["control"][1], b["after"][1]],
        )
        trial.exact(
            [r["rows"] for r in a["catalog"][1]["editions"]],
            [r["rows"] for r in b["catalog"][1]["editions"]],
        )
        for k in trial.MODES:
            expected = a["receipts"][k][2]
            if k == "resume" and trial.FAULTS[t] == "shared":
                expected = "mismatch"
            trial.exact(expected, b["receipts"][k][2])
    for k in trial.MODES:
        for sku in trial.ALL:
            if k == "resume" and sku in trial.ALL[-2:]:
                continue
            left, right = [data[k]["traces"].get(sku, {}) for data in (orig, scores)]
            trial.exact(
                [left.get(name) for name in ("checks", "shown", "total")],
                [right.get(name) for name in ("checks", "shown", "total")],
            )
    return scores, actual


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--fresh", type=Path)
    args = p.parse_args()
    scores, actual = compare(trial.load(), load(args.fresh))
    for k, v in scores.items():
        print(k, {a: b for a, b in v.items() if a != "traces"})
    print(actual)
