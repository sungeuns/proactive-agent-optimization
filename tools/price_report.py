"""Render the Korean offline capacity viewer from the paired local price sweeps."""

import argparse
import json
from pathlib import Path

from optional.woo.screen import inspect
from tools.slot_report import render

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "results/woo-prices.json"
TEMPLATE = ROOT / "tools/price-report.tpl"
OUTPUT = ROOT / "docs/price-report.ko.html"


def payload():
    stores = json.loads(REPORT.read_bytes())["stores"]
    samples = []
    for store in stores:
        (group,) = (g for g in store["sets"] if g["size"] == 100)
        for phase in ("before", "after"):
            cell = group[phase]
            reader = cell["reader"]
            if reader["openclaw"] != "2026.12.12" or set(reader["limits"]) != {
                "4096",
                "20000",
            }:
                raise ValueError("Unexpected reader configuration")
            for limit, paths in reader["limits"].items():
                if set(paths) != {"native", "native_text", "prices", "prices_text"}:
                    raise ValueError("Missing experimental control")
                for row in paths.values():
                    if (
                        row["requests"] != len(row["lengths"])
                        or row["requests"] != 100
                        or not 1 <= row["complete"] <= 100
                        or not all(0 < n <= int(limit) for n in row["lengths"])
                    ):
                        raise ValueError("Incomplete price sweep")
            samples.append(
                {
                    "sales": store["sales"],
                    "phase": phase,
                    "limits": reader["limits"],
                    "native": cell["native"],
                    "prices": cell["prices"],
                }
            )
    if [s["sales"] for s in samples] != [48, 48, 160, 160]:
        raise ValueError("Missing paired stores")
    widths = []
    for row in json.loads(REPORT.with_name("woo-price-width.json").read_bytes()):
        counts = {
            k: {name: v["complete"] for name, v in paths.items()}
            for k, paths in row["reader"]["limits"].items()
        }
        widths.append([row["sku_width"], "10" if row["shift"] else "2~3", counts])
    live = json.loads(REPORT.with_name("woo-price-trial.json").read_bytes())
    outcomes = []
    for k, arm in sorted(live["arms"].items()):
        results = []
        for t in live["trials"]:
            start = (t["first"] - t["origin"]) * 1000
            item = t["screens"][k]
            grade = inspect(
                item["samples"],
                start=start,
                end=start + 14000,
                eligible=t["audit"]["live"]["total"] <= 100000,
            )
            if grade != item["score"] or not grade["coverage"] or grade["flags"]:
                raise ValueError("Unresolved screen evidence")
            results.append(
                grade["brackets"][0]["by"] - start
                if grade["confirmed"]
                else grade["outcome"]
            )
        outcomes.append([arm, results])
    return {"samples": samples, "widths": widths, "outcomes": outcomes}


def generate():
    return render(TEMPLATE, "__PRICE_DATA__", payload())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    doc = generate()
    if args.check:
        if OUTPUT.read_bytes() != doc:
            raise SystemExit("Stale price report")
    else:
        OUTPUT.write_bytes(doc)
