"""Timing-only replay. Intersect the planned and saved sale windows at one-second resolution."""

import argparse
import json

from .dates import REPORT as DATES
from .dates import ZONES, utc
from .preflight import REPORT as PREFLIGHT
from .preflight import additional

REPORT = PREFLIGHT.with_name("woo-overlap.json")
RETRIES = (300, 900, 1800, 2700, 3600)


def compare(seconds_to_end, left_shift, right_shift):
    """All amounts are signed seconds from the planned start. Woo ends are inclusive."""
    first = max(0, left_shift)
    last = min(seconds_to_end, seconds_to_end + right_shift)
    if seconds_to_end <= 0 or left_shift >= seconds_to_end + right_shift:
        raise ValueError("Expected nonempty bounded planned and saved windows")
    hits = first == 0 and last >= 0
    return {
        "duration_detected": int(left_shift != right_shift),
        "start_detected": int(left_shift != 0),
        "end_detected": int(right_shift != 0),
        "both_checked_detected": int(bool(left_shift or right_shift)),
        "planned_start_hit": int(hits),
        "any_overlap": int(first <= last),
        "planned_seconds": seconds_to_end + 1,
        "overlapping_seconds": max(0, last - first + 1),
        **{
            f"start_or_{retry}s": int(hits or first <= retry <= last)
            for retry in RETRIES
        },
    }


def combine(rows):
    return {key: sum(row[key] for row in rows) for key in rows[0]}


def run():
    schedules = json.loads(PREFLIGHT.read_bytes())["stores"]
    controls = json.loads(DATES.read_bytes())["stores"]
    result = {}
    for zone in ZONES:
        expected = {
            key: (row["expected_from"], row["expected_to"])
            for key, row in controls[zone]["cases"].items()
            if row["expected_to"]
        }
        expected.update({key: (a, b) for key, (_, _, a, b) in additional().items()})
        shifts = schedules[zone]["before_shift_seconds"]
        if expected.keys() != shifts.keys() or schedules[zone][
            "matched_after_external_import"
        ] != len(expected):
            raise ValueError("Missing plan or verification")
        records = []
        for name, (start, end) in expected.items():
            length = int((utc(end) - utc(start)).total_seconds())
            records.append(compare(length, *shifts[name]))
        result[zone] = combine(records)
    return {
        "kind": "synthetic_timing_only",
        "per_zone": result,
        "total": combine(list(result.values())),
        "cases": sum(len(item["before_shift_seconds"]) for item in schedules.values()),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    output = json.dumps(run(), sort_keys=True, indent=2) + "\n"
    if args.check:
        if REPORT.read_text(encoding="utf-8") != output:
            raise SystemExit("Timing replay changed")
    else:
        print(output, end="")
