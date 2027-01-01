"""Which advantages survive an optimally chosen fixed second read?"""

import argparse
import json
import statistics

from tools.sale_times import require

from . import nativewatch_check as audit
from .shift_bound import best, deadline

RESULT = audit.RESULT.with_name("nativewatch-bounds.json")


def report():
    trial = audit.report()
    overlap = {}
    timings = {}
    windows = {}
    rows = trial["cases"]
    valid = {name: r for name, r in rows.items() if r["eligible"]}
    for name, r in valid.items():
        q = audit.record(name)
        origin = q["epoch"]
        trigger = next(
            op
            for op in q["ops"]
            if op["op"] in ("start", "sale") and op["price"] == 97500
        )
        first = q["lanes"]["html"]["checks"][0]["at"]
        opened = origin + r["start"] * 1000
        end = opened + 10000
        latest = deadline(first, opened, end, origin + 36000)
        require(opened <= trigger["completed"] < latest)
        windows[name] = [trigger["completed"] - first, latest - first]
    for mode in audit.lab.MODES:
        yes = [name for name, x in valid.items() if x["methods"][mode]["hit"]]
        no = sorted(set(valid) - set(yes))
        overlap[mode] = {}
        for other in ("html", "late", "filtered", "active", "plan", "instant"):
            y = [k for k in yes if valid[k]["methods"][other]["hit"]]
            overlap[mode][other] = {
                "both": y,
                "only_this": sorted(set(yes) - set(y)),
                "only_other": [k for k in no if valid[k]["methods"][other]["hit"]],
                "neither": [k for k in no if not valid[k]["methods"][other]["hit"]],
            }
        common = overlap[mode]["active"]["both"]
        timings[mode] = {
            "compared_with_active": common,
            "start_to_screen_ms": statistics.median(
                valid[name]["methods"][mode]["first_ms"] - 1000 * valid[name]["start"]
                for name in common
            )
            if common
            else None,
        }
    payloads = [v for r in rows.values() for v in r["history"]]
    return {
        "windows_ms": windows,
        "instant_check": best(list(windows.values())),
        "seconds": best(list(windows.values()), 1000),
        "paired": overlap,
        "matched": timings,
        "webhooks": len(payloads),
        "webhook_bytes": sum(v["bytes"] for v in payloads),
        "max_gap_ms": max(
            m["gap_ms"] for v in rows.values() for m in v["methods"].values()
        ),
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--write", action="store_true")
    data = report()
    if cli.parse_args().write:
        RESULT.write_text(json.dumps(data, indent=2) + "\n")
    require(data == json.loads(RESULT.read_bytes()))
    print(data["instant_check"], data["seconds"], data["matched"]["plan"])
