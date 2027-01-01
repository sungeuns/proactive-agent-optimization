"""Build the self-contained offline concurrency report from raw local measurements."""

import argparse
import json
from collections import Counter

from optional.woo import cohort, mixed, public_burst

from .slot_report import render

ROOT = cohort.ROOT
TEMPLATE = ROOT / "tools/cohort-report.tpl"
OUTPUT = ROOT / "docs/cohort-report.ko.html"
METRICS = ("sql", "cpu_us", "dispatches")


def read(path):
    return json.loads(path.read_bytes())


def totals(trials):
    costs = {k: Counter() for k in ("direct", "private", "public")}
    for t in trials:
        for row in t["samples"]:
            for lane, part in (("direct", "direct"), ("estimate", "private")):
                wave = row[lane]
                costs[part].update({k: sum(wave[k]) for k in METRICS})
                costs[part]["calls"] += len(wave["sql"])
            source = row["estimate"]["feed"]
            costs["public"].update({k: source[k] for k in METRICS})
            costs["public"]["calls"] += 1
    return costs


def shorter(trials, keep):
    """Drop whole matched unchanged pairs. Preserve enrollment and transitions."""
    if type(keep) is not int or not 0 <= keep <= 20:
        raise ValueError("Expected 0 to 20 unchanged pairs")
    return totals(
        [{"samples": t["samples"][: 2 + keep] + t["samples"][22:]} for t in trials]
    )


def projected():
    direct = read(ROOT / "results/woo-workload.json")["analysis"]["fixed"][
        "direct_resume"
    ]
    shared = read(ROOT / "results/woo-estimate.json")["fixed"]
    return {
        key: [
            cohort.N * direct["private"][key],
            cohort.N * shared["private"][key] + shared["public"][key],
        ]
        for key in METRICS
    }


def receipts(trial):
    result = {}
    for lane in cohort.LANES:
        wave = trial["change"][lane]
        finished = sorted(
            s["done_us"] for s in wave["slots"] if s and s["decision"] == "recorded"
        )
        if len(finished) != trial["limits"].count(100000):
            raise ValueError("Unexpected mixed-window result")
        result[lane] = finished
    return result


def payload():
    raw = read(cohort.REPORT)
    later = read(mixed.REPORT)
    burst = read(public_burst.REPORT)
    parts = totals(raw["trials"])
    if [parts[k]["calls"] for k in ("direct", "private", "public")] != [5100, 300, 56]:
        raise ValueError("Unexpected work or truncated observations")
    peak = raw["trials"][0]["samples"][22]
    rows = [
        {
            "label": "첫 실험 · 전원",
            **{k: sorted(peak[k]["done_us"]) for k in cohort.LANES},
        }
    ]
    for t in sorted(later["trials"], key=lambda t: t["limits"].count(100000)):
        first = "직접" if t["order"][0] == "direct" else "선별"
        number = t["limits"].count(100000)
        rows.append({"label": f"후속 · {number}명 · {first} 먼저", **receipts(t)})
    http = [
        {
            "ms": t["spread_ms"],
            "before": t["terms"]["before_coupon"],
            "method": t["mode"],
            **t["summary"],
        }
        for t in burst["trials"]
    ]
    if len(rows) != 9 or len(http) != 15:
        raise ValueError("Incomplete delivery or public measurements")
    return {
        "costs": parts,
        "shorter": [shorter(raw["trials"], i) for i in range(21)],
        "expected": projected(),
        "rows": rows,
        "http": http,
    }


def generate():
    return render(TEMPLATE, "__DATA__", payload())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    result = generate()
    if args.check:
        if OUTPUT.read_bytes() != result:
            raise SystemExit("Stale concurrency report")
    else:
        OUTPUT.write_bytes(result)
