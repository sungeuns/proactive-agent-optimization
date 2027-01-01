"""Assemble the offline one-CSV exercise with public synthetic data only."""

import argparse
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PAGE = ROOT / "docs/aisle.ko.html"


def build():
    body = (HERE / "aisle.html").read_text(encoding="utf-8")
    sources = {
        "BOUNDS_PANEL": "bounds.html",
        "BOUNDS": "bounds.js",
        "BOUNDS_UI": "bounds_ui.js",
        "FRONTIER_PANEL": "frontier.html",
        "FRONTIER": "frontier.js",
        "FRONTIER_UI": "frontier_ui.js",
        "MIXED_PANEL": "mixed.html",
        "MIXED": "mixed.js",
        "MIXED_UI": "mixed_ui.js",
        "MEET_PANEL": "meet.html",
        "MEET": "meet.js",
        "MEET_UI": "meet_ui.js",
        "CARRY_PANEL": "carry.html",
        "CARRY": "carry.js",
        "CARRY_UI": "carry_ui.js",
        "WHEN_PANEL": "when.html",
        "WHEN": "when.js",
        "MEND": "mend.js",
        "WHEN_UI": "when_ui.js",
        "LAUNCH": "launch.js",
        "STYLE": "aisle.css",
        "TWIN": "twin.js",
        "PATIENCE": "patience.js",
        "AISLE": "aisle.js",
        "ARCHIVE": "aisle_zip.js",
        "UI": "aisle_ui.js",
    }
    for token, file in sources.items():
        raw = (HERE / file).read_text(encoding="utf-8")
        marker = f"@{token}@"
        if (
            body.count(marker) != 1
            or "</script" in raw.lower()
            or "</style" in raw.lower()
        ):
            raise ValueError("Bad offline input")
        body = body.replace(marker, raw)
    sample = (ROOT / "examples/twin/pricewindow-third.csv").read_text(encoding="utf-8")
    return body.replace(
        "@SAMPLE@", json.dumps(sample, ensure_ascii=False).replace("<", "\\u003c")
    ).encode()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--check", action="store_true")
    data = build()
    if p.parse_args().check:
        if PAGE.read_bytes() != data:
            raise SystemExit("Rebuild the Aisle exercise")
    else:
        PAGE.write_bytes(data)
    print(PAGE.name, len(data))


if __name__ == "__main__":
    main()
