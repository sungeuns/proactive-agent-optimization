"""Build the self-contained Korean comparison of measured refresh payloads."""

import argparse
import json
from pathlib import Path

from tools.slot_report import render

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "tools/refresh-report.tpl"
OUTPUT = ROOT / "docs/refresh-report.ko.html"
SOURCE = ROOT / "results/price-refresh.json"
CASES = {
    "one",
    "unchanged",
    "cluster",
    "scattered",
    "ten_percent",
    "half",
    "all",
    "withdraw",
}


def payload():
    raw = json.loads(SOURCE.read_bytes())
    panels = {}
    if set(raw["panels"]) != {"100", "1000", "10000"}:
        raise ValueError("Missing catalog size")
    for size, group in raw["panels"].items():
        if set(group["cases"]) != CASES:
            raise ValueError("Missing movement condition")
        panels[size] = {}
        expected = {"conditional", "full", "delta", "dictionary"}
        for width in [100, 1000]:
            if width < int(size):
                expected.update((f"pages{width}", f"directory{width}"))
        for name, record in group["cases"].items():
            costs = {
                k: v for k, v in record["costs"].items() if k != "reset_on_missing"
            }
            if set(costs) != expected or any(
                not 0 <= c["body"] < c["total"] or c["requests"] < 1
                for c in costs.values()
            ):
                raise ValueError("Unexpected accounting")
            panels[size][name] = {
                "changes": record["changes"],
                "missing": record["missing"],
                "costs": costs,
                "mode": record["mode"],
            }

    periods = {}
    for experiment in raw["sequences"]:
        steps = experiment["prefixes"]
        if (
            [p["reads"] for p in steps] != [2, 10, 60, 120, 360]
            or experiment["seconds_between"] != 5
            or experiment["lost_at"] != 120
            or experiment["reads"] != 360
            or steps[-1]["including_initial"]
            != {k: v["total"] for k, v in experiment["totals"].items()}
        ):
            raise ValueError("Unexpected refresh series")
        periods[experiment["products"]] = {
            "totals": {p["reads"]: p["including_initial"] for p in steps},
            "recovered": experiment["delta_with_one_loss"],
        }
    if set(periods) != {100, 10000}:
        raise ValueError("Missing refresh series")
    live = json.loads((ROOT / "results/woo-terms-signal.json").read_bytes())
    shipping = {t["amount"]: t["summary"] for t in live["trials"]}
    pairs = raw["archive"]["pairs"]
    amounts = {
        key: sum(r["costs"][key]["total"] for r in pairs)
        for key in ("conditional", "reset_on_missing", "delta", "dictionary")
    }
    first = raw["panels"]["10000"]["initial"]
    with_start = {k: v + len(pairs) * first[k]["total"] for k, v in amounts.items()}
    return {
        "panels": panels,
        "periods": periods,
        "shipping": shipping,
        "archive": amounts,
        "cold": with_start,
        "windows": json.loads((ROOT / "results/terms-windows.json").read_bytes()),
    }


def generate():
    return render(TEMPLATE, "__REFRESH_DATA__", payload())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    rendered = generate()
    if args.check:
        if OUTPUT.read_bytes() != rendered:
            raise SystemExit("Stale refresh report")
    else:
        OUTPUT.write_bytes(rendered)
