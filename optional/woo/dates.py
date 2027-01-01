"""Run real product imports on five private WordPress stores, one timezone each."""

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

REPORT = Path(__file__).resolve().parents[2] / "results/woo-dates.json"
ZONES = ("Asia/Seoul", "America/New_York", "Europe/Paris", "Asia/Kolkata", "UTC")


def utc(value):
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def shift(stored, expected):
    if stored is None or expected is None:
        return None
    return int((utc(stored) - utc(expected)).total_seconds())


def summarize(panel):
    n = matched = shifted = 0
    for zone in ZONES:
        result = panel[zone]
        cases = result["cases"]
        if (
            result["zone"] != zone
            or result["imported"] != len(cases)
            or len(cases) != 16
        ):
            raise ValueError("Incomplete import")
        correct = 0
        for row in cases.values():
            same = all(
                row[f"expected_{k}"] == row[f"stored_{k}"] for k in ("from", "to")
            )
            if same != row["matches"]:
                raise ValueError("Inconsistent importer result")
            start = shift(row["stored_from"], row["expected_from"])
            end = shift(row["stored_to"], row["expected_to"])
            shifted += start is not None and start != 0 and start == end
            correct += same
        if result["matched"] != correct:
            raise ValueError("Inconsistent importer total")
        n += len(cases)
        matched += correct
    return {
        "imports": n,
        "matching_pairs": matched,
        "unchanged_duration_but_shifted": shifted,
    }


def run():
    from .runtime import store

    panel = {}
    for zone in ZONES:
        with store(zone=zone) as request:
            panel[zone] = request("dates")
    return {
        "wordpress": "7.2",
        "woocommerce": "11.4.1",
        "summary": summarize(panel),
        "stores": panel,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--save", action="store_true")
    args = parser.parse_args()
    report = run()
    output = json.dumps(report, sort_keys=True, indent=2) + "\n"
    if args.save:
        REPORT.write_text(output, encoding="utf8")
    elif args.check:
        if REPORT.read_text(encoding="utf8") != output:
            raise SystemExit("WooCommerce date results differ")
    else:
        print(output, end="")
