"""Publish the Korean offline evidence viewer from the frozen local experiment."""

import argparse
import base64
import hashlib
import json
import re

from optional.slot_scores import REPORT, predictions, score
from optional.slots import ROOT, SCREEN, panel
from pilot.display_cli import single_timely

TEMPLATE = ROOT / "tools/slot-report.tpl"
OUTPUT = ROOT / "docs/slot-report.ko.html"


def payload():
    raw = json.loads(SCREEN.read_bytes())
    summary = score(raw)
    if summary != json.loads(REPORT.read_bytes()):
        raise ValueError("Reconcile the recorded frames before rendering")
    guesses = predictions()
    cases = []
    for i, (spec, case) in enumerate(zip(panel(), raw["cases"], strict=True)):
        jobs = []
        for lane, job in zip(raw["lanes"], case["jobs"], strict=True):
            expected = guesses[lane][i]
            trace = job["evidence"]
            decision = single_timely(trace, case["deadline"])
            if trace["outcome"] == "quiet" and trace["coverage"]:
                decision = "quiet"
            jobs.append(
                {
                    "guess": expected,
                    "due": job["due"],
                    "read": job["read"],
                    "at": trace["brackets"][0]["by"] if trace["brackets"] else None,
                    "outcome": decision,
                    "fallback": not bool(re.fullmatch(r"14:0[1-7]", expected)),
                }
            )
        cases.append(
            {k: spec[k] for k in ("id", "lang", "kind", "start")}
            | {
                "activated": case["activated"],
                "deadline": case["deadline"],
                "jobs": jobs,
            }
        )
    return {
        "lanes": raw["lanes"],
        "cases": cases,
        "samples": summary["samples"],
        "maxGap": summary["largest_gap_ms"],
    }


def render(template, marker, data, *, source=None):
    if source is None:
        source = template.read_text(encoding="utf8")
    if source.count(marker) != 1:
        raise ValueError("Report template changed")
    text = json.dumps(data, separators=(",", ":")).replace("<", "\\u003c")
    source = source.replace(marker, text)
    for tag in ("script", "style"):
        pattern = f"<{tag}>(.*?)</{tag}>"
        (fragment,) = re.findall(pattern, source, re.DOTALL)
        digest = base64.b64encode(hashlib.sha256(fragment.encode()).digest()).decode()
        placeholder = f"__{tag.upper()}__"
        if source.count(placeholder) != 1:
            raise ValueError("Missing CSP digest placeholder")
        source = source.replace(placeholder, digest)
    return source.encode("utf8")


def generate():
    return render(TEMPLATE, "__SLOT_DATA__", payload())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    rendered = generate()
    if args.check:
        if OUTPUT.read_bytes() != rendered:
            raise SystemExit("Stale slot report")
    else:
        OUTPUT.write_bytes(rendered)
