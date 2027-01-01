"""Project only verified prices, decisions and alert times into the static explorer."""

import argparse
import json

from . import markup_channel as lab
from . import markup_depth

OUT = lab.live.ROOT / "docs/markup-channel-data.js"


def project(phase):
    # CSS either cross-checked the current rate or read C's rate directly.
    rate = phase["seen"].get("cssC", {}).get("shipping")
    return {
        **{k: phase["probe"][k] for k in ("unit", "shipping", "total")},
        "revoked": phase["revoked"],
        "lanes": {
            method: {
                "source": phase["seen"].get(method, {}).get("source"),
                "rate": rate if method.endswith("C") else None,
                "check": method in phase["carts"],
                "received": phase["received"] if method in phase["messages"] else None,
                "shown": phase["ack"] if method in phase["rows"] else None,
            }
            for method in lab.METHODS
        },
    }


def render():
    runs = {}
    for run in lab.RUNS:
        data = lab.parse(lab.measured(run).read_bytes())
        lab.audit(run, data)
        runs[run] = {
            case["name"]: [project(p) for p in case["phases"]] for case in data["cases"]
        }
    data = {"end": lab.END, "runs": runs, "depth": markup_depth.report()["rows"]}
    source = json.dumps(data, separators=(",", ":"))
    return f"window.OfferChannel = {source};\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    source = render().encode()
    if args.write:
        OUT.write_bytes(source)
    lab.need(OUT.read_bytes() == source)
    print("Channel explorer matches the audited store runs")


if __name__ == "__main__":
    main()
