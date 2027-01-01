"""Paired early-start audit. The time shifts use the same observed request lengths."""

import json
import sys
from itertools import product
from statistics import median

from . import catch_renew_rateshift as base
from . import catch_renew_rateshift_start_capture as capture
from .catch_renew_dispatch import need, sha

PIN = "f195915b49533ebc16f1501415115a1488097f617086a88b1c2ab90679f7f6b5"
OUT = base.OUT.with_name("catch-renew-rateshift-start.json")


def replay(trial, early):
    gate = 0 if early else trial["admits"][-1][0]
    times = []
    for key, t, at, _, _ in trial["work"]:
        earliest = trial["admits"][base.ITEMS.index(key)][0]
        gate = max(gate, earliest) + at - t
        times.append(gate)
    return times


def payload():
    raw = capture.OUT.read_bytes()
    need(sha(raw) == PIN)
    doc = json.loads(raw)
    need(doc["sources"] == capture.sources())
    shop = doc["shop"]
    plan = list(product(("html", "json"), ("full", "patch", "gap"), (False, True)))
    rows = base.audit(shop, 2, pipeline=plan + plan[::-1])
    for row, t in zip(rows, shop["trials"], strict=True):
        need(len(t["work"]) > 0 and type(t["early"]) is bool)
        row["early"] = t["early"]
        row["startUs"] = t["work"][0][1] // 1000
        row["lastUs"] = t["work"][-1][2] // 1000
        row["overlap"] = row["startUs"] < row["readyUs"]
        need(t["work"][-1][2] >= replay(t, t["early"])[-1])
        if len(t["work"]) == 10:
            row["waitReplayUs"] = replay(t, False)[-1] // 1000
            row["earlyReplayUs"] = replay(t, True)[-1] // 1000
    summary = {}
    for k in (False, True):
        rec = [r for r in rows if r["early"] == k]
        full = [r for r in rec if r["checked"] == 10]
        summary["early" if k else "wait"] = {
            "timely": sum(r["timely"] for r in rec),
            "shown": sum(r["screen"] == "shown" for r in rec),
            "unknown": sum(r["screen"] == "unknown" for r in rec),
            "startUs": median(r["startUs"] for r in rec),
            "overlap": sum(r["overlap"] for r in rec),
            "completed": len(full),
            "lastUs": median(r["lastUs"] for r in full) if full else None,
        }
    complete = [r for r in rows if r["checked"] == 10]
    trade = []
    for limit in (500, 750, 1000, 1250, 1500, 1600):
        trade.append(
            {
                "limitMs": limit,
                **{
                    mode: sum(r[mode + "ReplayUs"] < limit * 1000 for r in complete)
                    for mode in ("wait", "early")
                },
            }
        )
    return {
        "raw": PIN,
        "controls": 480,
        "runs": rows,
        "stats": summary,
        "completeOnly": len(complete),
        "modeled": trade,
    }


def main():
    value = payload()
    if sys.argv[1:] == ["--write"]:
        OUT.write_text(json.dumps(value, indent=2) + "\n")
    need(value == json.loads(OUT.read_bytes()))
    print(value["stats"], value["modeled"])


if __name__ == "__main__":
    main()
