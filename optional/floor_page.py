"""Derive an offline timeline and embed a network-free extension archive."""

import json

from tools import floor_kit

from . import floor_evidence
from .perk_page import fill
from .sub_page import attach

ROOT = floor_kit.ROOT
PAGE = ROOT / "docs/browser.ko.html"
SAMPLE = ROOT / "examples/floor-results.json"


def evidence():
    return [
        {
            "totals": floor_evidence.stats(rows),
            "events": [
                {"key": row["label"], "free": list(case[1:]), "out": row["by"]}
                for row, case in zip(rows, floor_evidence.p.CASES, strict=True)
            ],
        }
        for rows in floor_evidence.read()
    ]


def page():
    return attach(fill(PAGE.read_text(), "data", SAMPLE), floor_kit.package())


if __name__ == "__main__":
    SAMPLE.write_text(json.dumps(evidence(), separators=(",", ":")) + "\n")
    PAGE.write_text(page())
