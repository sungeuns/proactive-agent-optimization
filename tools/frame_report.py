"""Build the offline frame classifier from a private virtual screen rehearsal."""

import argparse
import json
from pathlib import Path

from optional.frame_trials import study
from pilot.display_cli import compare

from .slot_report import render

ROOT = Path(__file__).resolve().parents[1]
TRIAL = ROOT / "results/frame-trial.json"
TEMPLATE = ROOT / "tools/frame-report.tpl"
OUTPUT = ROOT / "docs/frames.ko.html"


def payload():
    data = json.loads(TRIAL.read_bytes())
    if compare(json.dumps(study(data)).encode()) != data.pop("summary"):
        raise ValueError("Recheck the archived frame trial")
    if any(
        type(i) is not int or not 0 <= i < len(data["images"])
        for pair in data["pairs"]
        for trace in pair
        for _, i in trace
    ):
        raise ValueError("Missing PNG")
    return data


def generate():
    return render(TEMPLATE, "__FRAME_TRIAL__", payload())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    if parser.parse_args().check:
        if OUTPUT.read_bytes() != generate():
            raise SystemExit("Stale frame classifier")
    else:
        OUTPUT.write_bytes(generate())
