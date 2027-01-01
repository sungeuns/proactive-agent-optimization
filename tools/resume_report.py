"""Offline viewer and independently scoreable pairs from post-insert interruptions."""

import argparse
import json

from optional.woo import resume_trial as trial
from pilot.display_cli import compare

from .receipt_pairs import screen_pair
from .slot_report import ROOT, render

TEMPLATE = ROOT / "tools/resume-report.tpl"
OUTPUT = ROOT / "docs/resume.ko.html"


def contrasts():
    for m in trial.METHODS:
        yield m, m + "_data"
    for suffix in ("", "_data"):
        for m in trial.METHODS[:-1]:
            yield m + suffix, "claim" + suffix


def study(data, left, right):
    if (left, right) not in contrasts():
        raise ValueError("Compare exactly one change at a time")
    return screen_pair(data, left, right, trial.PRIMARY, trial.DEADLINE)


def payload():
    data = json.loads(trial.REPORT.read_bytes())
    summary = trial.verify(data)
    analyses = []
    for a, b in contrasts():
        pair = study(data, a, b)
        stats = compare(json.dumps(pair).encode())
        for key, arm in ((a, "A"), (b, "B")):
            side = stats["arms"][arm]
            if (
                side["single_timely"]["hit"] != summary[key]["success"]
                or side["timely_still_visible_at_or_after_end"]
                or stats["eligible_pairs"] != summary[key]["primary"]
            ):
                raise ValueError("Paired results disagree")
        analyses.append(
            {
                "a": a,
                "b": b,
                "pairs": stats["eligible_single_timely"],
                "bounds": stats["B_minus_A_bounds_pp"],
            }
        )
    return {
        "summary": summary,
        "pairs": analyses,
        "primary": sorted(trial.PRIMARY),
        "rows": data["rows"],
    }


def generate():
    return render(TEMPLATE, "__RESUME__", payload())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true")
    options = {a + "-" + b: (a, b) for a, b in contrasts()}
    mode.add_argument("--export", choices=tuple(options))
    args = parser.parse_args()
    if args.export:
        raw = json.loads(trial.REPORT.read_bytes())
        trial.verify(raw)
        print(json.dumps(study(raw, *options[args.export]), separators=(",", ":")))
    elif args.check:
        if OUTPUT.read_bytes() != generate():
            raise SystemExit("Stale display recovery report")
    else:
        OUTPUT.write_bytes(generate())
