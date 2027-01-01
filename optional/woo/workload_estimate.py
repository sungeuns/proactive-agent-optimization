"""Cost replay for the shipping estimate arm. Does not start a store or send alerts."""

import argparse
import json
from math import ceil
from pathlib import Path

from .reader import CEILING, COUPON, SKU
from .workload import FIELDS, require, scale, validate
from .workload import REPORT as SOURCE

REPORT = Path(__file__).resolve().parents[2] / "results/woo-estimate.json"
PERIODS = (0, 4, 8, 12, 24)
SCENARIOS = ("measured", "no_coupon", "extra_fee", "fee_removed", "optional_coupon")


def estimate(view, discount=COUPON):
    """Use only a qualifying public product and the known one-zone settings."""
    _, sku, price, available = view["item"]
    rule = view["terms"]
    require(
        sku == SKU
        and available == 1
        and type(price) is int
        and type(discount) is int
        and 0 <= discount < price
        and type(rule["before_coupon"]) is bool
        and all(type(rule[k]) is int and rule[k] > 0 for k in ("fee", "minimum")),
        "Unsupported terms",
    )
    net = price - discount
    basis = price if rule["before_coupon"] else net
    return net if basis >= rule["minimum"] else net + rule["fee"]


def confirm(sample, scenario):
    """Actual checkout only in the measured arm. Counterfactuals are synthetic."""
    rows = sample["rows"]
    total = rows["fresh"]["quote"]["total"]
    if scenario == "measured":
        return total
    if scenario in ("no_coupon", "optional_coupon"):
        # Published minimum is 100k in both trials. Without a coupon both rules
        # use the full item price, and only the 99,999 product incurs shipping.
        price = rows["attached"]["item"][2]
        undiscounted = price if price >= 100000 else price + 15000
        return undiscounted if scenario == "no_coupon" else min(undiscounted, total)
    if scenario in ("extra_fee", "fee_removed"):
        return total + (15000 if scenario == "extra_fee" or sample["step"] < 24 else 0)
    raise ValueError("Unknown stress case")


def replay(data, period=0, scenario="measured", *, stop=False, either=False):
    """Leave cart confirmation mandatory. The estimate only selects calls."""
    public, private, records = [], [], []
    for trial in data["trials"]:
        previous = None
        recorded = None
        for sample in trial["samples"]:
            if recorded is not None and stop:
                break
            step = sample["step"]
            view = sample["rows"]["attached"]
            public.append(view)
            if recorded is not None:
                continue
            price = view["item"][2]
            key = (price, view["terms"])
            predicted = estimate(view)
            if either:
                predicted = min(predicted, estimate(view, 0))
            changed = key != previous
            previous = key
            periodic = period > 0 and step % period == 0
            if step == 0 or periodic or (changed and predicted <= CEILING):
                private.append(sample["rows"]["fresh"])
                actual = confirm(sample, scenario)
                if step and actual <= CEILING:
                    recorded = step
        records.append(recorded)

    def costs(rows):
        return {"calls": len(rows), **{k: sum(r[k] for r in rows) for k in FIELDS}}

    return {"public": costs(public), "private": costs(private), "records": records}


def crossover(row, control, key, factor):
    """Smallest whole audience meeting the requested ratio with public reuse."""
    margin = control["private"][key] - factor * row["private"][key]
    return ceil(factor * row["public"][key] / margin) if margin > 0 else None


def run(data):
    validate(data)
    report = {}
    for schedule in ("fixed", "on_demand"):
        comparison = data["analysis"][schedule]["direct_resume"]
        estimates = {}
        for period in PERIODS:
            row = replay(data, period, stop=schedule == "on_demand")
            require(
                row["records"] == comparison["records"], "Lost a measured opportunity"
            )
            if not period:
                report[schedule] = row
            estimates[str(period)] = {
                "counts": row,
                "shared": {str(n): scale(row, n, True) for n in (1, 2, 10, 100)},
                "unshared_100": scale(row, 100, False),
                "minimum_readers": {
                    key: {
                        str(f): crossover(row, comparison, key, f) for f in (1, 10, 100)
                    }
                    for key in ("sql", "cpu_us")
                },
            }
        report[schedule + "_periods"] = estimates
    stress = {}
    for scenario in SCENARIOS:
        oracle = [
            next(
                (
                    s["step"]
                    for s in t["samples"][1:]
                    if confirm(s, scenario) <= CEILING
                ),
                None,
            )
            for t in data["trials"]
        ]
        row = {"first_eligible": oracle}
        for label, period, either in (
            ("assume_full", 0, False),
            ("also_check_no_coupon", 0, True),
            ("every_fourth", 4, False),
        ):
            result = replay(data, period, scenario, either=either)
            row[label] = {
                "records": result["records"],
                "checks": result["private"]["calls"],
            }
        stress[scenario] = row
    report["sensitivity"] = stress
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    result = run(json.loads(SOURCE.read_bytes()))
    if args.save:
        REPORT.write_text(
            json.dumps(result, sort_keys=True, separators=(",", ":")) + "\n",
            encoding="utf-8",
        )
    elif json.loads(REPORT.read_bytes()) != result:
        raise SystemExit("Stale estimate replay")
