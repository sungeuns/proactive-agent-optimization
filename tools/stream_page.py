"""Assemble an offline, independently checkable public stream comparison."""

import argparse
import base64
import json

from optional import (
    cutoff_browser,
    cutoff_check,
    cutoff_close,
    cutoff_history,
    cutoff_live,
    cutoff_woo,
    sprint_check,
    sprint_guard,
    sprint_history,
    sprint_live,
    sprint_woo,
    stream_bridge,
    stream_check,
    stream_interest,
    stream_live,
    stream_scale,
    stream_woo,
)
from tools import cutoff_kit, sprint_kit, stream_kit
from tools.sale_times import require

ROOT = stream_kit.ROOT
DEST = ROOT / "docs/stream.ko.html"


def cutoff():
    history = json.loads(cutoff_history.REPORT.read_bytes())
    cutoff_history.verify(history)
    return {
        "cases": {
            case: cutoff_check.verify(
                json.loads(cutoff_live.path(case).read_bytes()), case
            )
            for case in cutoff_live.CASES
        },
        "closing": cutoff_close.grade(json.loads(cutoff_close.REPORT.read_bytes())),
        "parallel": {
            lag: cutoff_close.grade(
                json.loads((ROOT / f"results/cutoff-parallel-{lag}.json").read_bytes()),
                lag,
            )
            for lag in (0, 100)
        },
        "retained": cutoff_browser.verify(
            json.loads(cutoff_browser.REPORT.read_bytes())
        )["retained"],
        "races": cutoff_woo.grade(json.loads(cutoff_woo.REPORT.read_bytes()))[
            "choices"
        ],
        "prices": history["bareket"]["exclusive"]["same_amount_pairs"],
        "kit": base64.b64encode(cutoff_kit.package()).decode(),
    }


def sprint():
    capacity = sprint_woo.grade(json.loads(sprint_woo.REPORT.read_bytes()))
    out = {}
    for mode, series, reuse in [
        ("fresh", "baseline", False),
        ("old", "baseline", True),
        ("reuse", "guard", True),
    ]:
        stores = capacity[series]
        trials = [s for store in stores for s in store["series"] if s["reuse"] is reuse]
        counts = [
            b["success"]
            for s in trials
            for b in s["batches"]
            if b["success"] is not None
        ]
        require(len(counts) == 4 and sum(counts) == sum(s["checks"] for s in trials))
        out[mode] = {
            "hits": sum(counts),
            "runs": counts,
            "calls": sum(s["calls"] for s in trials),
            "wrong": sum(x["controls"]["wrong"] for x in stores) if reuse else None,
            "pairs": sum(x["controls"]["pairs"] for x in stores) if reuse else None,
        }
    history = json.loads(sprint_history.OUT.read_bytes())
    sprint_history.verify(history)
    return {
        "screen": [
            sprint_check.verify(json.loads(sprint_live.path(i).read_bytes()), i)[
                "groups"
            ]
            for i in (0, 1)
        ],
        "load": out,
        "race": sprint_guard.verify(json.loads(sprint_guard.OUT.read_bytes())),
        "fuel": history["fuel"]["0"],
        "shop": dict(sprint_history.totals(history)),
        "kit": base64.b64encode(sprint_kit.package()).decode(),
    }


def evidence():
    bridge = json.loads(stream_bridge.REPORT.read_bytes())
    require(stream_bridge.report(bridge["capture"]) == bridge)
    events = json.loads(stream_interest.OUT.read_bytes())
    stream_interest.verify(events)
    rows = {}
    for name, study in events.items():
        rows[name] = {}
        for label in (
            "any-10",
            "any-100",
            "cart-10",
            "return-1",
            "return-10",
            "return-100",
        ):
            v = study["cases"][label]
            fields = (
                "watches",
                "owners",
                "max",
                "personal",
                "shared",
                "known_pack",
                "carts",
                "individual",
                "unique",
            )
            rows[name][label] = {k: v[k] for k in fields}
            require(v["personal"] + 3 * v["carts"] == v["cost"]["direct"])
            require(v["personal"] + v["shared"] + 3 * v["carts"] == v["cost"]["shared"])
    return {
        "cutoff": cutoff(),
        "sprint": sprint(),
        "trial": [
            stream_check.verify(json.loads(stream_live.path(i).read_bytes()), i)[
                "groups"
            ]
            for i in (0, 1)
        ],
        "history": rows,
        "scale": stream_scale.verify(json.loads(stream_scale.OUT.read_bytes())),
        "capacity": stream_woo.grade(json.loads(stream_woo.REPORT.read_bytes())),
        "bridge": bridge["summary"],
        "kit": base64.b64encode(stream_kit.package()).decode(),
    }


def render():
    page = (ROOT / "tools/stream.html").read_text()
    for key, value in (
        ("DATA", json.dumps(evidence(), separators=(",", ":")).replace("<", "\\u003c")),
        ("APP", (ROOT / "tools/stream_ui.js").read_text()),
    ):
        token = "/* " + key + " */"
        require(page.count(token) == 1 and "</script" not in value.lower())
        page = page.replace(token, value)
    return page.encode()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--check", action="store_true")
    args = cli.parse_args()
    output = render()
    if args.check:
        require(DEST.read_bytes() == output)
    else:
        DEST.write_bytes(output)
    print(DEST)
