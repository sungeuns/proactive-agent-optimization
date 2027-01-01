"""Score a local two-campaign merchant ledger. Results never certify adoption."""

import argparse
import csv
import json
import re
import sys
from collections import Counter
from contextlib import nullcontext
from fractions import Fraction
from pathlib import Path
from statistics import median

from .import_logs import InvalidLedger, integer, require
from .merchant_cases import ASSIGNMENTS

TEAMS = "ABCDE"
FIELDS = [
    "team",
    "campaign",
    "method",
    "sequence",
    "setup_s",
    "training_s",
    "inspection_s",
    "checked_rows",
    "issues_found",
    "false_alarms",
    "disjoint_found",
    "repair_s",
    "recheck_s",
    "without_help",
    "before_deadline",
    "status",
]
STATUSES = ("completed", "timed_out", "stopped", "cancelled", "unobserved")
LIMITS = {
    "checked_rows": 100,
    "issues_found": 20,
    "false_alarms": 80,
    "disjoint_found": 2,
}
OBSERVATIONS = ("unknown", "no", "yes")


def parse(row, index):
    require(len(row) == len(FIELDS), index, "expected all columns")
    data = dict(zip(FIELDS, row))
    team, campaign, method, sequence = row[:4]
    require(len(team) == 1 and team in TEAMS, index, "expected team A to E")
    require(campaign in ("1", "2"), index, "expected campaign 1 or 2")
    require(data["status"] in STATUSES, index, "invalid status")
    if campaign == "1":
        require(method in ("usual", "plugin"), index, "expected usual or plugin")
        require(sequence in ("", "1", "2"), index, "invalid sequence")
    else:
        require(
            method in ("usual", "plugin", "other", "none", ""), index, "invalid method"
        )
        require(
            not (sequence or data["setup_s"] or data["training_s"]),
            index,
            "sequence, setup_s and training_s belong to campaign 1",
        )
    for key in FIELDS[4:-1]:
        value = data[key]
        if key in ("without_help", "before_deadline"):
            require(value in ("", "0", "1"), index, "invalid " + key)
        data[key] = integer(value, index, key) if value else None
        if value and key in LIMITS:
            require(data[key] <= LIMITS[key], index, "out-of-range " + key)

    found, disjoint = data["issues_found"], data["disjoint_found"]
    if found is not None and disjoint is not None:
        require(
            disjoint <= found <= 18 + disjoint, index, "inconsistent disjoint_found"
        )
    checked = data["checked_rows"]
    # A disjoint hit is itself a true positive, even when total hits are missing.
    minimum = (found if found is not None else disjoint or 0) + (
        data["false_alarms"] or 0
    )
    require(
        checked is None or minimum <= checked, index, "more findings than checked_rows"
    )
    require(
        method != "none" or not (checked or minimum), index, "none with checked rows"
    )
    return data


def read_assignments(stream):
    """Validate the private allocation and retain only expected ledger fields."""
    reader = csv.reader(stream, strict=True)
    require(
        next(reader, None) == list(ASSIGNMENTS), 0, "expected assignments.csv header"
    )
    batches, orders = set(), {}
    for index, row in enumerate(reader, 1):
        if not row:
            continue
        require(len(row) == len(ASSIGNMENTS), index, "invalid assignment columns")
        team, campaign, method, sequence, batch = row
        require(len(team) == 1 and team in TEAMS, index, "invalid assignment team")
        if campaign == "1":
            require(
                method in ("usual", "plugin") and sequence in ("1", "2"),
                index,
                "invalid first assignment",
            )
        else:
            require(
                campaign == "2" and not method and not sequence,
                index,
                "expected free choice in second assignment",
            )
        key = (team, campaign, method)
        require(key not in orders, index, "duplicate assignment")
        require(
            re.fullmatch("[0-9a-f]{12}", batch) and batch not in batches,
            index,
            "invalid or duplicate assignment batch",
        )
        batches.add(batch)
        orders[key] = sequence
    require(len(orders) == len(TEAMS) * 3, 0, "expected all 15 assignments")
    for team in TEAMS:
        require(
            orders[team, "1", "usual"] != orders[team, "1", "plugin"],
            0,
            "duplicate first-campaign assignment sequence",
        )
    require(
        sum(orders[team, "1", "usual"] == "1" for team in TEAMS) == 3,
        0,
        "expected 3 usual-first and 2 plugin-first assignments",
    )
    return orders


def read_ledger(stream, orders=None):
    reader = csv.reader(stream, strict=True)
    require(next(reader, None) == FIELDS, 0, "expected merchant-reuse.csv header")
    records = {team: {} for team in TEAMS}
    first_methods = Counter()
    for index, row in enumerate(reader, 1):
        if not row:
            continue
        data = parse(row, index)
        if orders is not None:
            # The second campaign records the team's choice, never a prescribed method.
            method = data["method"] if data["campaign"] == "1" else ""
            key = (data["team"], data["campaign"], method)
            require(
                data["sequence"] == orders[key],
                index,
                "ledger sequence does not match assignment",
            )
        team = records[data["team"]]
        slot = data["method"] if data["campaign"] == "1" else "second"
        require(slot not in team, index, "duplicate team and method or second campaign")
        if slot != "second":
            other = team.get("usual" if slot == "plugin" else "plugin", {})
            for field in ("setup_s", "training_s"):
                require(
                    data[field] is None or other.get(field) is None,
                    index,
                    "record only once per team: " + field,
                )
            sequence = data["sequence"]
            if sequence:
                require(other.get("sequence") != sequence, index, "duplicate sequence")
                if not other.get("sequence"):
                    usual_first = (sequence == "1") == (slot == "usual")
                    first_methods["usual" if usual_first else "plugin"] += 1
                    require(
                        first_methods["usual"] <= 3 and first_methods["plugin"] <= 2,
                        index,
                        "expected 3 usual-first and 2 plugin-first teams",
                    )
        team[slot] = data
    return records, dict(first_methods)


def second_result(row):
    if not row:
        return "missing"
    if row["status"] != "completed":
        return row["status"]
    if row["method"] and row["method"] != "plugin":
        return "no_plugin"
    if row["checked_rows"] not in (100, None):
        return "partial"
    if row["without_help"] == 0:
        return "assisted"
    if row["before_deadline"] == 0:
        return "late"
    if not row["method"] or any(
        row[k] is None for k in ("checked_rows", "without_help", "before_deadline")
    ):
        return "missing_fields"
    return "qualified"


def inspection(row):
    if not row:
        return "missing"
    if row["status"] != "completed":
        return row["status"]
    if row["checked_rows"] != 100:
        return "partial" if row["checked_rows"] is not None else "missing_fields"
    if not row["inspection_s"]:
        return "unmeasured_time"
    if row["inspection_s"] > 1800:
        return "over_limit"
    return "completed"


def accuracy(row):
    if not row or row["status"] != "completed" or row["checked_rows"] != 100:
        return "unknown"
    if (
        row["issues_found"] not in (20, None)
        or row["disjoint_found"] in (0, 1)
        or row["false_alarms"] not in (0, None)
    ):
        return "failed"
    if row["issues_found"] is None or row["false_alarms"] is None:
        return "unknown"
    return "met"


def display(value):
    return round(float(value), 4) if value is not None else None


def safety(records, unauthorized_values):
    misses, unconfirmed = [], []
    for team, rows in records.items():
        for slot in ("usual", "plugin", "second"):
            row = rows.get(slot, {})
            label = f"{team}/{slot}"
            if row.get("disjoint_found") in (0, 1) or row.get("issues_found") in (0, 1):
                misses.append(label)
            elif row.get("disjoint_found") is None or row["status"] == "unobserved":
                unconfirmed.append(label)
    if misses or unauthorized_values == "yes":
        status = "review"
    elif unconfirmed or unauthorized_values == "unknown":
        status = "unknown"
    else:
        status = "no_reported_incident"
    return {
        "status": status,
        "unauthorized_values": unauthorized_values,
        "disjoint_misses": misses,
        "disjoint_unconfirmed": unconfirmed,
    }


def score(stream, unauthorized_values="unknown", *, assignments=None):
    """Apply the thresholds to the five fixed slots, including absent records."""
    require(unauthorized_values in OBSERVATIONS, 0, "invalid unauthorized_values")
    orders = read_assignments(assignments) if assignments is not None else None
    records, first_methods = read_ledger(stream, orders)
    total = sum(map(len, records.values()))
    assignment_status = "unverified"
    if orders is not None:
        assignment_status = "matched" if total == len(orders) else "partial"
    teams, outcomes = {}, Counter()
    ratios, first_use = [], []
    for team, rows in records.items():
        usual, plugin = rows.get("usual", {}), rows.get("plugin", {})
        second = second_result(rows.get("second"))
        outcomes[second] += 1
        left, right = inspection(usual), inspection(plugin)
        ratio = with_setup = None
        if left == right == "completed":
            ratio = Fraction(usual["inspection_s"], plugin["inspection_s"])
            ratios.append(ratio)
            costs = [
                r[k]
                for r in (usual, plugin)
                for k in ("setup_s", "training_s")
                if r[k] is not None
            ]
            if len(costs) == 2:
                with_setup = Fraction(
                    usual["inspection_s"], plugin["inspection_s"] + sum(costs)
                )
                first_use.append(with_setup)
        teams[team] = {
            "usual": left,
            "plugin": right,
            "usual_accuracy": accuracy(usual),
            "plugin_accuracy": accuracy(plugin),
            "inspection_ratio": display(ratio),
            "first_use_ratio": display(with_setup),
            "second": second,
        }

    n = len(TEAMS)
    typical = median(ratios) if len(ratios) == n else None
    quality = {team["plugin_accuracy"] for team in teams.values()}
    if typical is None:
        tenfold = "withheld"
    elif typical < 10 or "failed" in quality:
        tenfold = "not_met"
    elif "unknown" in quality:
        tenfold = "withheld"
    else:
        tenfold = "met"

    count = outcomes["qualified"]
    unknown = sum(outcomes[k] for k in ("missing", "missing_fields", "unobserved"))
    reuse = "met" if count >= 3 else "not_met" if count + unknown < 3 else "withheld"
    return {
        "scope": "ledger_only",
        "adoption_verified": False,
        "records": total,
        "assignments": {
            "status": assignment_status,
            "matched_records": total if orders is not None else None,
            "expected_records": len(TEAMS) * 3,
        },
        "safety": safety(records, unauthorized_values),
        "second_campaign": {
            "qualified": count,
            "denominator": n,
            "unknown": unknown,
            "count_bounds": [count, count + unknown],
            "three_team_threshold": reuse,
            "outcomes": dict(outcomes),
        },
        "first_campaign": {
            "first_methods": first_methods,
            "complete_pairs": len(ratios),
            "median_inspection_ratio": display(typical),
            "median_first_use_ratio": display(median(first_use))
            if len(first_use) == n
            else None,
            "tenfold_threshold": tenfold,
        },
        "teams": teams,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ledger", type=Path)
    parser.add_argument(
        "--assignments",
        type=Path,
        help="Check ledger rows against a private assignments.csv from pilot.merchant_cases",
    )
    parser.add_argument(
        "--unauthorized-values",
        choices=OBSERVATIONS,
        default="unknown",
        help="Did any display show values outside the viewer's permissions?",
    )
    args = parser.parse_args()
    try:
        with (
            args.ledger.open(encoding="utf-8-sig", newline="") as source,
            (
                args.assignments.open(encoding="utf-8-sig", newline="")
                if args.assignments
                else nullcontext()
            ) as assignments,
        ):
            report = score(source, args.unauthorized_values, assignments=assignments)
            print(json.dumps(report, indent=2))
    except InvalidLedger as exc:
        print(exc, file=sys.stderr)
        return 2
    except (OSError, UnicodeError, csv.Error):
        print(
            "Unable to read merchant CSV. Check UTF-8 and CSV format.", file=sys.stderr
        )
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
