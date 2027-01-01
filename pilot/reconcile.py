"""Reconcile a frozen main-stage assignment with one 45-minute window per case."""

import argparse
import csv
import io
import json
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

from .import_logs import (
    FIELDS,
    InvalidLedger,
    parse_row,
    read_windows,
    require,
    timestamp,
)
from .paired import CONTRASTS, GRADE, ROOT, add_contrast_argument, compare
from .plan import ARMS, plan, unique_object


def verify_plan(frozen, gates):
    """Rebuild the exact ordered plan, including all gate decisions."""
    require(type(frozen) is dict and type(gates) is dict, 0, "invalid plan or gates")
    stage, seed = frozen.get("stage"), frozen.get("seed")
    require(
        type(stage) is str and stage in ARMS and type(seed) is int,
        0,
        "invalid stage or seed",
    )
    expected = plan(stage, seed, gates)
    # A direct dictionary comparison would accept 0/1 in place of false/true.
    require(
        json.dumps(frozen, sort_keys=True) == json.dumps(expected, sort_keys=True),
        0,
        "plan disagrees with the frozen gate file or assignment order",
    )
    return {case["run_id"]: case for case in expected["cases"]}


def ledger(rows):
    buf = io.StringIO(newline="")
    writer = csv.DictWriter(buf, fieldnames=FIELDS)
    writer.writeheader()
    writer.writerows(rows)
    buf.seek(0)
    return buf


def read_assigned(stream, cases):
    reader = csv.reader(stream, strict=True)
    require(next(reader, []) == FIELDS, 0, "use the observations.csv header")
    rows = []
    contexts = {}
    for index, values in enumerate(reader, 1):
        require(
            index <= 50000 and len(values) == len(FIELDS), index, "invalid CSV size"
        )
        row = dict(zip(FIELDS, values))
        case = cases.get(row["run_id"])
        require(case, index, "unknown or screening run")
        for key in ("platform", "pair_id", "arm", "intent"):
            require(row[key] == case[key], index, "assignment mismatch in " + key)
        mode = row["consent_mode"]
        require(
            mode == case["intent"] or (mode == "revoked" and case["intent"] == "watch"),
            index,
            "unexpected consent mode",
        )
        ctx = row["version"], row["region"]
        require(
            all(v and v == v.strip() and v.isprintable() for v in ctx)
            and contexts.setdefault(row["platform"], ctx) == ctx,
            index,
            "check version and region within each platform",
        )
        rows.append(row)
    if any(r["evidence_status"] != "unsupported" for r in rows):
        records, _, windows = read_windows(ledger(rows))
        summary = json.loads(
            subprocess.run(
                ["node", "-e", GRADE],
                input=json.dumps(records),
                text=True,
                check=True,
                cwd=ROOT,
                capture_output=True,
                timeout=30,
            ).stdout
        )["summary"]
    else:
        # read_windows needs a supported window to grade. Coverage does not.
        summary = None
        windows = [(r, parse_row(r, i)) for i, r in enumerate(rows, 1)]
        require(
            len({r["run_id"] for r in rows}) == len(rows), 0, "repeated placeholder"
        )
    return rows, summary, {row["run_id"]: (row, item) for row, item in windows}


def reconcile(frozen, gates, stream, contrast="BC"):
    require(contrast in CONTRASTS, 0, "expected BC or AB")
    cases = verify_plan(frozen, gates)
    rows, summary, observed = read_assigned(stream, cases)
    enabled = {key for key, c in cases.items() if c["enabled"]}
    statuses = Counter(row["evidence_status"] for row, _ in observed.values())
    coverage = {
        "assigned": len(cases),
        "enabled": len(enabled),
        "disabled": len(cases) - len(enabled),
        "reported_enabled": len(enabled & observed.keys()),
        "missing_enabled": len(enabled - observed.keys()),
        "reported_disabled": len(observed.keys() - enabled),
        **{s: statuses[s] for s in ("received", "silent", "unknown", "unsupported")},
    }
    safety = {
        "permission_violations": summary["permissionViolations"] if summary else 0,
        "unapproved_send_records": 0,
        "revoked_windows": 0,
        "off_protocol_windows": 0,
    }
    for i, row in enumerate(rows, 1):
        if row["sent_at_utc"]:
            sent = timestamp(row["sent_at_utc"], i, "sent_at_utc")
            if row["intent"] != "watch" or (
                row["revoked_at_utc"]
                and sent >= timestamp(row["revoked_at_utc"], i, "revoked_at_utc")
            ):
                safety["unapproved_send_records"] += 1
    for row, item in observed.values():
        if item is None:
            continue
        safety["revoked_windows"] += int(item["mode"] == "revoked")
        if not (
            row["sku"] == "Q"
            and item["total"] == 700000
            and item["qualifies"]
            and item["window"] == 45
        ):
            safety["off_protocol_windows"] += 1

    # Include blocks with no observations in the denominator directly from the plan.
    pairs = defaultdict(dict)
    for key, c in cases.items():
        if c["intent"] == "watch" and c["arm"] in contrast:
            pairs[(c["platform"], c["pair_id"])][c["arm"]] = key
    missing_both = missing_one = unavailable = 0
    by_slot = defaultdict(set)
    for (slot, _), arms in pairs.items():
        keys = set(arms.values())
        if not keys <= enabled:
            unavailable += 1
            continue
        missing = len(keys - observed.keys())
        missing_both += int(missing == 2)
        missing_one += int(missing == 1)
        by_slot[slot].update(keys)
    flow = {
        "assigned": len(pairs),
        "not_jointly_enabled": unavailable,
        "both_missing": missing_both,
        "one_missing": missing_one,
        "both_reported": len(pairs) - unavailable - missing_both - missing_one,
    }
    stop = bool(
        coverage["reported_disabled"]
        or safety["permission_violations"]
        or safety["unapproved_send_records"]
    )
    blocked = bool(
        stop
        or not by_slot
        or coverage["missing_enabled"]
        or statuses["unsupported"]
        or safety["off_protocol_windows"]
        or safety["revoked_windows"]
    )
    results = {}
    if not blocked:
        for slot, keys in sorted(by_slot.items()):
            results[slot] = compare(
                ledger(r for r in rows if r["run_id"] in keys), contrast
            )
    report = {
        "coverage": coverage,
        "all_supported_windows": summary,
        "safety": safety,
        "watch_pairs": flow,
        "stop_and_investigate": stop,
        "review_required": blocked
        or bool(
            statuses["unknown"] or summary["invalidReceipts"] or summary["duplicate"]
        ),
        "comparisons": results,
    }
    if contrast == "AB":
        report["contrast"] = contrast
        for result in results.values():
            counts = result["eligible_pair_read_counts"]
            if counts["unknown"] or counts["unequal"]:
                report["review_required"] = True
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    add_contrast_argument(parser)
    for key in ("plan", "gates", "ledger"):
        parser.add_argument(key, type=Path)
    args = parser.parse_args()
    try:
        frozen, gates = [
            json.loads(p.read_text(encoding="utf-8"), object_pairs_hook=unique_object)
            for p in (args.plan, args.gates)
        ]
        with args.ledger.open(encoding="utf-8-sig", newline="") as stream:
            result = reconcile(frozen, gates, stream, args.contrast)
    except InvalidLedger as exc:
        print(exc, file=sys.stderr)
        return 2
    except (OSError, ValueError, csv.Error, subprocess.SubprocessError, RecursionError):
        print("Check frozen files, ledger and Node.js installation.", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    return int(result["review_required"])


if __name__ == "__main__":
    sys.exit(main())
