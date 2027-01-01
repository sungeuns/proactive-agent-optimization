"""Render the two measured builds and a separate paired offline model."""

import argparse
import base64
import json
from pathlib import Path

from optional import handoff_evidence as audit
from tools import handoff_kit

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "docs/handoff.ko.html"
FIELDS = ("right", "wrong", "opportunity", "calls", "late", "changed_correct")


def totals(batch):
    return {key: batch[key] for key in FIELDS}


def measured(path, check):
    raw = json.loads(path.read_text())
    report = check(raw)

    def age(case, arm):
        row = raw["cases"][case][arm]
        if row["result"]["alerts"]:
            return row["finished"] - row["result"]["alerts"][0]["checked"]
        return None

    return {
        case: {
            arm: {"age": age(case, arm)}
            | {
                key: row[key]
                for key in (
                    "goal",
                    "seen",
                    "hit",
                    "wrong",
                    "late",
                    "http",
                    "first_ms",
                    "before_ready",
                )
            }
            for arm, row in entries.items()
        }
        for case, entries in report["cases"].items()
    }


def render():
    source = (ROOT / "tools/handoff.html").read_text()
    model = json.loads((ROOT / "results/handoff-replay.json").read_text())
    data = {
        "kit": base64.b64encode(handoff_kit.package()).decode("ascii"),
        "control": measured(audit.REPORT, audit.verify),
        "release": measured(audit.RELEASE, audit.verify_release),
        "timing": {
            pair: {arm: totals(row) for arm, row in rows.items()}
            for pair, rows in model["timing"].items()
        },
        "media": {
            arm: {mode: totals(row["total"]) for mode, row in modes.items()}
            for arm, modes in model["main"].items()
        },
    }
    if len(data["timing"]) != 40 or source.count("PACKET_HERE") != 1:
        raise ValueError("Check the replay source or template")
    return source.replace(
        "PACKET_HERE", json.dumps(data, separators=(",", ":")).replace("<", "\\u003c")
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--check", action="store_true")
    if cli.parse_args().check:
        if PAGE.read_text() != render():
            raise SystemExit("Rebuild with python -m tools.handoff_page")
    else:
        PAGE.write_text(render())
    print(PAGE)
