"""Compare prespecified watch windows with the benchmark's shared grader."""

import argparse
import csv
import json
import subprocess
import sys
from pathlib import Path

from .import_logs import InvalidLedger, read_windows, require, timestamp

ROOT = Path(__file__).resolve().parents[1]
CONTRASTS = ("BC", "AB")
GRADE = """
const rows = JSON.parse(require('node:fs').readFileSync(0, 'utf8'));
process.stdout.write(JSON.stringify(require('./docs/engine.js').grade(rows)));
"""


def add_contrast_argument(parser):
    parser.add_argument(
        "--contrast",
        choices=CONTRASTS,
        default="BC",
        help="BC measures C minus B (schedule, primary). AB measures B minus A (JSON-LD, secondary).",
    )


def outcome_bounds(pair_status, valid, contrast="BC"):
    """Keep an observed side fixed when bounding the effect of missing receipts."""
    control, treatment = contrast
    both = neither = control_only = treatment_only = low = high = 0
    for left, right in pair_status:
        low += int(right in valid) - int(left in valid or left == "unknown")
        high += int(right in valid or right == "unknown") - int(left in valid)
        if "unknown" in (left, right):
            continue
        if left in valid and right in valid:
            both += 1
        elif left in valid:
            control_only += 1
        elif right in valid:
            treatment_only += 1
        else:
            neither += 1
    n = both + control_only + treatment_only + neither
    return {
        "both": both,
        "neither": neither,
        f"{control}_only": control_only,
        f"{treatment}_only": treatment_only,
        "complete_pairs": n,
        f"{treatment}_minus_{control}_pp": (
            round(100 * (treatment_only - control_only) / n, 3) if n else None
        ),
        "eligible_pairs_including_unknown": len(pair_status),
        "missingness_bounds_pp": (
            [round(100 * v / len(pair_status), 3) for v in (low, high)]
            if pair_status
            else None
        ),
    }


def markup_checks(eligible):
    """Report realized read counts and the stricter one-shot outcome for A/B."""
    reads = {"equal": 0, "unequal": 0, "unknown": 0}
    single = []
    for first, second, results in eligible:
        if not first or not second:
            reads["unknown"] += 1
        else:
            reads["equal" if int(first) == int(second) else "unequal"] += 1
        # Leave unobserved receipts unknown even for the one-shot endpoint.
        single.append(
            tuple(
                "miss" if r.get("invalid") or r.get("duplicate") else r["status"]
                for r in results
            )
        )
    return {
        "contrast": "AB",
        "eligible_pair_read_counts": reads,
        "one_valid_only": outcome_bounds(single, {"timely", "late"}, "AB"),
    }


def compare(stream, contrast="BC"):
    require(contrast in CONTRASTS, 0, "expected BC or AB")
    control, treatment = contrast
    records, skipped, windows = read_windows(stream)
    grade = json.loads(
        subprocess.run(
            ["node", "-e", GRADE],
            input=json.dumps(records),
            text=True,
            check=True,
            cwd=ROOT,
            capture_output=True,
            timeout=30,
        ).stdout
    )
    details = {r["id"]: r for r in grade["details"]}
    pairs = {}
    for index, (row, item) in enumerate(windows, 1):
        for k in ("pair_id", "platform", "version", "region"):
            v = row[k]
            require(
                v and v.strip() == v and v.isprintable(),
                index,
                "missing or invalid " + k,
            )
        arm = row["arm"]
        pair = pairs.setdefault(row["pair_id"], {})
        require(
            arm in (control, treatment) and arm not in pair,
            index,
            f"expected one {control} and one {treatment} per pair",
        )
        pair[arm] = row, item
    eligible = []
    negative = unsupported = 0
    contexts = set()
    for index, pair in enumerate(pairs.values(), 1):
        require(
            len(pair) == 2,
            index,
            "missing arm, record a verified unsupported or unknown window",
        )
        (base, left), (added, right) = pair[control], pair[treatment]
        keys = ("platform", "version", "region", "intent", "consent_mode")
        require(
            all(base[k] == added[k] for k in keys), index, "mismatched pair context"
        )
        contexts.add(tuple(base[k] for k in keys[:3]))
        if left is None or right is None:
            unsupported += 1
            continue
        require(
            base["sku"] == added["sku"]
            and base["stock"] == added["stock"]
            and left["total"] == right["total"]
            and left["qualifies"] == right["qualifies"],
            index,
            "mismatched offer",
        )
        for k in ("truth_start_utc", "truth_end_utc"):
            require(
                timestamp(base[k], index, k) == timestamp(added[k], index, k),
                index,
                "mismatched window",
            )
        if left["mode"] == "watch" and left["qualifies"]:
            results = details[left["id"]], details[right["id"]]
            eligible.append((base["read_count"], added["read_count"], results))
        else:
            negative += 1
    require(
        len(contexts) == 1, 0, "use a separate file per platform, version and region"
    )
    positive = [tuple(r["status"] for r in results) for _, _, results in eligible]
    report = {
        "pairs": len(pairs),
        "unsupported_pairs": unsupported,
        "negative_pairs": negative,
        "unsupported_windows": skipped,
        "all_supported_windows": grade["summary"],
        "before_expiry": outcome_bounds(positive, {"timely", "late"}, contrast),
        "under_15_minutes": outcome_bounds(positive, {"timely"}, contrast),
    }
    if contrast == "AB":
        report.update(markup_checks(eligible))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    add_contrast_argument(parser)
    parser.add_argument("ledger", type=Path)
    args = parser.parse_args()
    try:
        with args.ledger.open(encoding="utf-8-sig", newline="") as stream:
            print(json.dumps(compare(stream, args.contrast), indent=2))
    except InvalidLedger as exc:
        print(exc, file=sys.stderr)
        return 2
    except (OSError, csv.Error, UnicodeError, subprocess.SubprocessError):
        print(
            "Unable to score. Check the CSV structure and Node.js installation.",
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
