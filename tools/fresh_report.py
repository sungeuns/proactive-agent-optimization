"""Generate the Korean cache comparison from recorded browser and OpenClaw trials."""

import argparse
import json

from optional.woo.fresh_scores import REPORT, RESULTS, ROOT, load, require, score
from tools.slot_report import render

TEMPLATE = ROOT / "tools/fresh-report.tpl"
OUTPUT = ROOT / "docs/fresh-report.ko.html"


def payload():
    stores = load()
    require(score(stores) == json.loads(REPORT.read_bytes()), "Unreconciled trial")
    tool = json.loads((RESULTS / "fetch-freshness.json").read_bytes())
    stats = {}
    for trial in tool["rows"]:
        samples = trial["samples"]
        stats[trial["spec"]["id"]] = [sum(s["requests"] for s in samples), len(samples)]
    require(
        sum(v[0] for v in stats.values()) == len(tool["calls"]), "Wrong request count"
    )
    return {
        "stores": stores,
        "openclaw": {
            "default": stats["default"],
            "noStore": stats["no_store"],
            "off": stats["client_off"],
            "revision": stats["revision_url"],
        },
    }


def generate():
    return render(TEMPLATE, "__FRESH_DATA__", payload())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    rendered = generate()
    if args.check:
        require(OUTPUT.read_bytes() == rendered, "Stale freshness report")
    else:
        OUTPUT.write_bytes(rendered)
