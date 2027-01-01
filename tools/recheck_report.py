"""Regrade the live HTTP traces for an offline Korean viewer."""

import argparse
import base64
import json

from optional.woo.recheck_trial import (
    CASES,
    KEYS,
    LANES,
    REPORT,
    RESERVE,
    RESERVE_LANES,
    RESERVE_REPORT,
)
from optional.woo.screen import inspect
from pilot.display_cli import single_timely

from . import change_drill
from .slot_report import ROOT, render

TEMPLATE = ROOT / "tools/recheck-report.tpl"
OUTPUT = ROOT / "docs/recheck-report.ko.html"


def project(t):
    start = t["start"] * 1000
    end = start + 4000
    base = t["base"]
    jobs = []
    for k in KEYS:
        screen = t["screens"][k]
        score = inspect(screen["samples"], start=start, end=end, eligible=t["eligible"])
        if score != screen["score"]:
            raise ValueError("Incorrect observation")
        status = single_timely(score, end) if t["eligible"] else score["outcome"]
        logs = t["reads"][k]
        if not score["coverage"]:
            status = "unknown"
        jobs.append(
            {
                "status": status,
                "strict": score["confirmed"],
                "spill": "visible_at_or_after_end" in score["flags"],
                "first": score["brackets"][0]["by"] if score["brackets"] else None,
                "samples": score["counts"]["samples"],
                "reads": [
                    [
                        r["sent"] - base,
                        r["got"] - base,
                        r["status"],
                        r["start"],
                        r["bytes"],
                        r["applied"],
                    ]
                    for r in logs
                ],
                "cart": [
                    row["carts"][k][0] - base for row in t["rows"] if k in row["carts"]
                ],
                "primed": t["prime"][k]["start"],
            }
        )
    return {
        "kind": t["spec"][0],
        "start": start,
        "changes": [
            [
                r["published"] - base,
                (r["store"]["alarm"] * 1000 - base) if "alarm" in r["store"] else None,
            ]
            for r in t["history"][1:]
        ],
        "jobs": jobs,
    }


def panel(path, cases, lanes):
    study = json.loads(path.read_bytes())
    if (
        tuple(study["lanes"]) != lanes
        or study["orders"] != 0
        or [t["spec"] for t in study["trials"]] != json.loads(json.dumps(cases))
    ):
        raise ValueError("Check study order or orders")
    return [project(t) for t in study["trials"]]


def payload():
    return {
        "cases": panel(REPORT, CASES, LANES),
        "reserve": panel(RESERVE_REPORT, RESERVE, RESERVE_LANES),
        "zip": base64.b64encode(change_drill.packet()).decode(),
        "example": change_drill.baseline(),
        "expected": change_drill.expected(),
    }


def generate():
    return render(TEMPLATE, "__RECHECK__", payload())


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--check", action="store_true")
    rendered = generate()
    if p.parse_args().check:
        if OUTPUT.read_bytes() != rendered:
            raise SystemExit("Rebuild recheck report")
    else:
        OUTPUT.write_bytes(rendered)
