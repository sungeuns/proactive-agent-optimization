"""Build the static layout comparison only from independently replayed evidence."""

import argparse
import json

from . import markup_shape as study

OUT = study.live.ROOT / "docs/markup-shape-data.js"


def project(phase):
    lanes = {}
    for method in study.METHODS:
        seen = phase["seen"].get(method, {})
        meta = phase["extract"].get(method)
        lanes[method] = {
            "source": seen.get("source"),
            "quote": seen.get("shipping"),
            "check": method in phase["carts"],
            "received": phase["received"] if method in phase["messages"] else None,
            "shown": phase["ack"] if method in phase["rows"] else None,
            "bytes": phase["bytes"][method[-1]] if meta else 0,
            "truncated": meta["truncated"] if meta else False,
        }
    return {
        **{key: phase["probe"][key] for key in ("unit", "shipping", "total")},
        "revoked": phase["revoked"],
        "lanes": lanes,
    }


def render():
    data = {
        "end": study.END,
        "primary": list(study.PRIMARY),
        "controls": list(study.CONTROLS),
        "runs": {},
    }
    for run in study.RUNS:
        raw = study.parse(study.measured(run).read_bytes())
        _, _, observations = study.audit(run, raw)
        cases = data["runs"][run] = {}
        for case in raw["cases"]:
            name, phases = case["name"], case["phases"]
            first = phases[0]
            cases[name] = {
                "selected": observations[name][0][0]["textE"]["choice"],
                "preflightBytes": sum(
                    first["bytes"][key[-1]] for key in case["preflight"]
                ),
                "phases": [project(p) for p in phases],
            }
    return "window.OfferShape = " + json.dumps(data, separators=(",", ":")) + ";\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    source = render().encode()
    if args.write:
        OUT.write_bytes(source)
    study.need(OUT.read_bytes() == source)
    print("HTML shape explorer matches the measured layouts and alerts")


if __name__ == "__main__":
    main()
