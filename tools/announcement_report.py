"""Build a self-contained evidence viewer from the isolated extraction trials."""

import argparse
import base64
import json

from optional.announcement_limits import REPORT, scores
from optional.woo import excerpt_trial as trial
from tools import start_report
from tools.public_time import package
from tools.slot_report import ROOT, render

TEMPLATE = ROOT / "tools/announcement-report.tpl"
OUTPUT = ROOT / "docs/announcement-report.ko.html"


def demo():
    example = ROOT / "examples/start"
    return package(
        (example / "merchant.json").read_bytes(),
        "merchant",
        (example / "binding.json").read_bytes(),
        "2032-01-01T00:00Z",
    )


def project(t):
    case, layout, ad, start = t["spec"]
    # Share the grade reconstruction and the signed time offsets with the
    # earlier screen report. Only these new lanes use reader excerpts.
    jobs = start_report.project(t, 3)["jobs"]
    origin = t["base"] // 1000
    samples = t["extraction"]["samples"]
    if trial.plan(samples, origin) != t["checks"]:
        raise ValueError("Reader plan differs from the recorded schedule")
    for i, (k, idx) in enumerate(zip(trial.KEYS, trial.INDEX, strict=True)):
        sample = samples[idx]
        s = sample["results"]["text"]
        jobs[i].update(
            {
                "text": s["text"],
                "truncated": s["truncated"],
                "extractor": s["extractor"],
                "media": sample["media"],
                "checks": t["checks"][k],
            }
        )
    return {"case": case, "layout": layout, "ad": ad, "start": start, "jobs": jobs}


def payload():
    data = json.loads(trial.REPORT.read_bytes())
    if data["orders"] or tuple(data["lanes"]) != trial.LANES:
        raise ValueError("Unexpected trial")
    cases = []
    for spec, t in zip(trial.CASES, data["trials"], strict=True):
        if spec != tuple(t["spec"]):
            raise ValueError("Unexpected announcement")
        cases.append(project(t))
    budgets = []
    for study in json.loads(REPORT.read_bytes()):
        stats = scores(study["pages"])
        if stats != study["scores"]:
            raise ValueError("Check archived counts")
        budgets.append(
            [
                study["max_chars"],
                *(stats[k + ".text"] for k in ("plain", "short", "negotiated")),
            ]
        )
    return {
        "cases": cases,
        "budgets": budgets,
        "zip": base64.b64encode(demo()).decode(),
    }


def generate():
    return render(TEMPLATE, "__ANNOUNCEMENTS__", payload())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    rendered = generate()
    if parser.parse_args().check:
        if OUTPUT.read_bytes() != rendered:
            raise SystemExit("Rebuild the announcement report")
    else:
        OUTPUT.write_bytes(rendered)
