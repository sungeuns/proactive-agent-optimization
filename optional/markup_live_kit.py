"""Project validated observations into an offline, label-free study."""

import argparse
import json

from . import markup_live as live

OUT = live.ROOT / "docs/markup-live.js"


def project(phase):
    return {
        **{k: phase["probe"][k] for k in ("unit", "shipping", "fee", "total")},
        "revoked": phase["revoked"],
        "lanes": {
            method: {
                "read": method in phase["seen"],
                "check": method in phase["carts"],
                "received": phase["received"] if method in phase["messages"] else None,
                "shown": phase["ack"] if method in phase["rows"] else None,
            }
            for method in live.METHODS
        },
    }


def studies(packing):
    runs = {}
    for run in live.RUNS:
        data = live.parse(live.measured(run, packing=packing).read_bytes())
        live.audit(run, data, packing=packing)
        runs[run] = {
            case["name"]: [project(p) for p in case["phases"]] for case in data["cases"]
        }
    return runs


def render():
    return (
        "window.OfferLive = "
        + json.dumps(
            {"end": live.END, "runs": studies(False), "packing": studies(True)},
            separators=(",", ":"),
        )
        + ";\n"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    source = render()
    if args.write:
        OUT.write_text(source, encoding="utf-8")
    live.need(OUT.read_text(encoding="utf-8") == source)
    print("Restart lab checked against the WooCommerce ledgers")


if __name__ == "__main__":
    main()
