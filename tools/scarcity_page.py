"""Build a self-contained Korean finite-stock planning exercise."""

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "docs/scarcity.ko.html"


def render():
    source = (ROOT / "tools/scarcity.html").read_text()
    plans = json.loads((ROOT / "results/scarcity-plan.json").read_text())["plans"]
    replay = json.loads((ROOT / "results/scarcity-replay.json").read_text())
    # Ship no cart contents. The second exercise only uses measured durations.
    compact = {
        "plans": {
            f"{p['floor']}/{p['waves']}/{int(p['sweep'])}": p["sizes"] for p in plans
        },
        "times": replay["durations_ms"],
    }
    if (
        source.count("PACKET_HERE") != 1
        or len(compact["times"]) != 100
        or len(compact["plans"]) != 36
    ):
        raise ValueError("Check scarcity inputs")
    return source.replace(
        "PACKET_HERE",
        json.dumps(compact, separators=(",", ":")).replace("<", "\\u003c"),
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--check", action="store_true")
    if p.parse_args().check:
        if PAGE.read_text() != render():
            raise SystemExit("Rebuild with python -m tools.scarcity_page")
    else:
        PAGE.write_text(render())
    print(PAGE)
