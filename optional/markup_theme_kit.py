"""Derive the public, offline reader comparison from the audited theme records."""

import argparse
import json

from . import markup_theme as study

OUT = study.live.ROOT / "docs/markup-theme-data.js"


def phase(row):
    # Never put an original page, agent response, or browser profile in the kit.
    lanes = {}
    for method in study.METHODS:
        seen = row["seen"].get(method)
        lanes[method] = {
            "source": seen["source"] if seen else None,
            "unit": seen["unit"] if seen else None,
            "shipping": seen["shipping"] if seen else None,
            "check": method in row["carts"],
            "sent": method in row["messages"],
            "shown": method in row["rows"],
        }
    return {
        "unit": row["probe"]["unit"],
        "shipping": row["probe"]["shipping"],
        "revoked": row["revoked"],
        "bytes": {} if row["revoked"] else row["bytes"],
        "cartAt": row["cartAt"],
        "cartDone": row["cartDone"],
        "sent": row["sent"],
        "received": row["received"],
        "ack": row["ack"],
        "lanes": lanes,
    }


def project(theme, run, data):
    study.audit(theme, run, data)
    return [
        {
            "theme": theme,
            "run": run,
            "name": case["name"],
            "steps": [phase(p) for p in case["phases"]],
        }
        for case in data["cases"]
    ]


def render():
    records = []
    for theme in study.THEMES:
        for run in study.RUNS:
            data = study.parse(study.measured(theme, run).read_bytes())
            records.extend(project(theme, run, data))
    output = {
        "end": study.END,
        "limit": study.LIMIT,
        "primary": list(study.PRIMARY),
        "records": records,
    }
    return "window.OfferThemes = " + json.dumps(output, separators=(",", ":")) + ";\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    source = render().encode()
    if args.write:
        OUT.write_bytes(source)
    study.need(OUT.read_bytes() == source)
    print("Theme and reader comparison matches the audited requests and displays")


if __name__ == "__main__":
    main()
