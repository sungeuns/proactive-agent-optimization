"""Compare prespecified B and C watch windows with the benchmark's shared grader."""

import argparse
import csv
import json
import subprocess
import sys
from pathlib import Path

from .import_logs import InvalidLedger, read_windows, require, timestamp

ROOT = Path(__file__).resolve().parents[1]
GRADE = """
const rows = JSON.parse(require('node:fs').readFileSync(0, 'utf8'));
process.stdout.write(JSON.stringify(require('./docs/engine.js').grade(rows)));
"""


def outcome_bounds(pair_status, valid):
    """Keep an observed side fixed when bounding the effect of missing receipts."""
    both = neither = b_only = c_only = low = high = 0
    for b, c in pair_status:
        low += int(c in valid) - int(b in valid or b == "unknown")
        high += int(c in valid or c == "unknown") - int(b in valid)
        if "unknown" in (b, c):
            continue
        if b in valid and c in valid:
            both += 1
        elif b in valid:
            b_only += 1
        elif c in valid:
            c_only += 1
        else:
            neither += 1
    n = both + b_only + c_only + neither
    return {
        "both": both,
        "neither": neither,
        "B_only": b_only,
        "C_only": c_only,
        "complete_pairs": n,
        "C_minus_B_pp": round(100 * (c_only - b_only) / n, 3) if n else None,
        "eligible_pairs_including_unknown": len(pair_status),
        "missingness_bounds_pp": (
            [round(100 * v / len(pair_status), 3) for v in (low, high)]
            if pair_status
            else None
        ),
    }


def compare(stream):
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
    statuses = {r["id"]: r["status"] for r in grade["details"]}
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
            arm in ("B", "C") and arm not in pair,
            index,
            "expected one B and one C per pair",
        )
        pair[arm] = row, item
    positive = []
    negative = unsupported = 0
    contexts = set()
    for index, pair in enumerate(pairs.values(), 1):
        require(
            len(pair) == 2,
            index,
            "missing arm, record a verified unsupported or unknown window",
        )
        (b, left), (c, right) = pair["B"], pair["C"]
        keys = ("platform", "version", "region", "intent", "consent_mode")
        require(all(b[k] == c[k] for k in keys), index, "mismatched pair context")
        contexts.add(tuple(b[k] for k in keys[:3]))
        if left is None or right is None:
            unsupported += 1
            continue
        require(
            b["sku"] == c["sku"]
            and b["stock"] == c["stock"]
            and left["total"] == right["total"]
            and left["qualifies"] == right["qualifies"],
            index,
            "mismatched offer",
        )
        for k in ("truth_start_utc", "truth_end_utc"):
            require(
                timestamp(b[k], index, k) == timestamp(c[k], index, k),
                index,
                "mismatched window",
            )
        if left["mode"] == "watch" and left["qualifies"]:
            positive.append((statuses[left["id"]], statuses[right["id"]]))
        else:
            negative += 1
    require(
        len(contexts) == 1, 0, "use a separate file per platform, version and region"
    )
    return {
        "pairs": len(pairs),
        "unsupported_pairs": unsupported,
        "negative_pairs": negative,
        "unsupported_windows": skipped,
        "all_supported_windows": grade["summary"],
        "before_expiry": outcome_bounds(positive, {"timely", "late"}),
        "under_15_minutes": outcome_bounds(positive, {"timely"}),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ledger", type=Path)
    args = parser.parse_args()
    try:
        with args.ledger.open(encoding="utf-8-sig", newline="") as stream:
            print(json.dumps(compare(stream), indent=2))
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
