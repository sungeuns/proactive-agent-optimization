"""Render the two real-time appointment panels with their recorded coverage flags."""

import argparse
import json

from optional.woo import start_corrections as revised
from optional.woo import start_trial as first
from optional.woo.screen import inspect
from pilot.display_cli import single_timely

from .slot_report import ROOT, render

TEMPLATE = ROOT / "tools/start-report.tpl"
OUTPUT = ROOT / "docs/start-report.ko.html"


def project(trial, number):
    case, ko, ad, actual = trial["spec"]
    start = 1000 * actual
    end = start + 4000
    jobs = []
    for key in first.KEYS:
        trace = trial["screens"][key]
        score = inspect(
            trace["samples"], start=start, end=end, eligible=trial["eligible"]
        )
        if score != trace["score"]:
            raise ValueError("Invalid archived screen classification")
        episode = score["brackets"]
        if trial["eligible"]:
            timely = single_timely(score, end)
        else:
            timely = score["outcome"]
        jobs.append(
            {
                "cart": [
                    s["carts"][key][0] - trial["base"]
                    for s in trial["rows"]
                    if key in s["carts"]
                ],
                "time": episode[0]["by"] if episode else None,
                "last": episode[-1]["last"] if episode else None,
                "strict": score["confirmed"],
                "spill": "visible_at_or_after_end" in score["flags"],
                "outcome": timely,
                "samples": score["counts"]["samples"],
            }
        )
    return {
        "experiment": number,
        "case": case,
        "korean": ko,
        "ad": ad,
        "start": actual,
        "jobs": jobs,
    }


def payload():
    panels = {p: [] for p in ("aligned", "changed", "revised", "lost", "controls")}
    for index, study in enumerate((first, revised), 1):
        data = json.loads(study.REPORT.read_bytes())
        if data["orders"] or tuple(data["lanes"]) != study.LANES:
            raise ValueError("Unexpected study")
        for spec, row in zip(study.CASES, data["trials"], strict=True):
            if tuple(row["spec"]) != spec:
                raise ValueError("Unexpected case order")
            panel = {
                "aligned": "aligned",
                "shift": "revised",
                "lost": "lost",
                "late": "changed",
                "early": "changed",
            }.get(spec[0], "controls")
            panels[panel].append(project(row, index))
    return panels


def generate():
    return render(TEMPLATE, "__START_DATA__", payload())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    if parser.parse_args().check:
        if OUTPUT.read_bytes() != generate():
            raise SystemExit("Stale start report")
    else:
        OUTPUT.write_bytes(generate())
