"""Build the stand-alone calculator from verified anonymous page counts."""

import argparse
import hashlib
import json
import sys
from pathlib import Path

if __name__ == "__main__" and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from optional import dispatch_demand

TOOLS = Path(__file__).resolve().parent
OUT = TOOLS.parent / "docs/dispatch.ko.html"
PIN = "bc3a6d9de6733e44e5a3967dd72be65d369fdd2608675e636dfae157fb721ebb"


def build():
    raw = dispatch_demand.OUT.read_bytes()
    if hashlib.sha256(raw).hexdigest() != PIN:
        raise ValueError("Check the dispatch demand data before building")
    data = json.loads(raw)
    dispatch_demand.validate(data)
    # No need to include original archive digests, product or user identifiers.
    public = {
        key: {"cases": panel["cases"], "traffic": panel["traffic"]}
        for key, panel in data.items()
    }
    values = {
        "CSS": (TOOLS / "dispatch_ui.css").read_text(encoding="utf-8"),
        "JS": (TOOLS / "dispatch_ui.js").read_text(encoding="utf-8"),
        "DATA": json.dumps(public, separators=(",", ":")).replace("<", r"\u003c"),
    }
    page = (TOOLS / "dispatch_ui.html").read_text(encoding="utf-8")
    for key, source in values.items():
        token = "{{" + key + "}}"
        if (
            page.count(token) != 1
            or "</script" in source.lower()
            or "</style" in source.lower()
        ):
            raise ValueError(f"Invalid page template or {key} source")
        page = page.replace(token, source)
    return page.encode("utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    page = build()
    if args.check:
        if OUT.read_bytes() != page:
            raise ValueError(
                "Rebuild docs/dispatch.ko.html with python3 -B -m tools.dispatch_page"
            )
    else:
        OUT.write_bytes(page)
    print("Dispatch · 162 cases ·", len(page), "bytes")


if __name__ == "__main__":
    main()
