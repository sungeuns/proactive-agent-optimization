"""Publish only the measurements used by the offline HTTP comparison."""

import argparse
import json

from . import markup_wire as study

OUT = study.live.ROOT / "docs/markup-wire-data.js"


def phase(row):
    lanes = {}
    for method in study.METHODS:
        seen = row["seen"].get(method)
        lanes[method] = {
            "reads": [
                [item["kind"], item["status"], item["wire"], item["zip"]]
                for item in row["requests"].get(method, ())
            ],
            "source": seen["source"] if seen else None,
            "total": seen["unit"] + seen["shipping"] if seen else None,
            "checked": method in row["carts"],
            "sent": method in row["messages"],
            "hit": method in row["rows"] and row["ack"] < study.END,
        }
    return {
        "actual": row["probe"]["total"],
        "ack": row["ack"],
        "received": row["received"],
        "lanes": lanes,
    }


def render():
    result = {}
    for run in study.RUNS:
        data = study.parse(study.measured(run).read_bytes())
        study.audit(run, data)
        result[run] = {
            case["name"]: [phase(p) for p in case["phases"]] for case in data["cases"]
        }
    public = {"limit": study.LIMIT, "end": study.END, "runs": result}
    return "window.OfferWire = " + json.dumps(public, separators=(",", ":")) + ";\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    source = render().encode()
    if args.write:
        OUT.write_bytes(source)
    study.need(OUT.read_bytes() == source)
    print("HTTP explorer matches both measured histories")


if __name__ == "__main__":
    main()
