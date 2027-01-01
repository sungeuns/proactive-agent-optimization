"""Generate an offline skill installer and replay the exact local WooCommerce traces."""

import argparse
import base64
import json

from optional import skill_window
from optional.woo import receipt_trial, skill_trial

from . import receipt_pairs, skill_kit
from .slot_report import ROOT, render

TEMPLATE = ROOT / "tools/agent-report.tpl"
OUTPUT = ROOT / "docs/agent.ko.html"


def receiver():
    data = json.loads(receipt_trial.REPORT.read_bytes())
    analyses = receipt_pairs.pairs(data)
    runs = []
    for i, row in enumerate(data["rows"], 1):
        case = row["case"]
        runs.append(
            {
                "case": case,
                "n": i,
                "primary": case in receipt_trial.PRIMARY,
                "open": row["cart"][int(case == "later")]["time"],
                "end": row["cutoff"],
                "stops": row["stop"],
                "totals": [q["total"] for q in row["cart"]],
                "screens": {
                    k: {
                        "log": v["samples"],
                        "spans": v["score"]["brackets"],
                        "status": v["score"]["outcome"]
                        if v["score"]["coverage"]
                        else "unknown",
                        "calls": [c[k]["check"] for c in row["calls"]],
                    }
                    for k, v in row["screens"].items()
                },
            }
        )
    return {"pairs": analyses, "runs": runs, "totals": receipt_trial.verify(data)}


def payload():
    shop = json.loads(skill_trial.REPORT.read_bytes())
    counts = skill_trial.verify(shop)
    trial = json.loads(skill_window.REPORT.read_bytes())
    skill_window.verify(trial)
    rows = []
    for r in shop["rows"]:
        rows.append(
            {
                "amount": r["amount"],
                "changed": r["change"],
                "totals": [c["raw"]["total"] for c in r["carts"]],
                "fees": [c["raw"]["shipping"] for c in r["carts"]],
                "checks": {
                    k: [v["status"] for v in trace] for k, trace in r["traces"].items()
                },
            }
        )
    return {
        "receiver": receiver(),
        "zip": base64.b64encode(skill_kit.package()).decode(),
        "rows": rows,
        "counts": counts,
        "windows": [
            r for r in trial["virtual"] if r["size"] == 100 and r["case"] == "match"
        ],
        "bound": trial["live"]["read_by_ms"] - trial["live"]["changed_ms"],
    }


def generate():
    return render(TEMPLATE, "__TRIAL__", payload())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    data = generate()
    if parser.parse_args().check:
        if OUTPUT.read_bytes() != data:
            raise SystemExit("Stale agent report")
    else:
        OUTPUT.write_bytes(data)
