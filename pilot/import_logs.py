"""Validate the pilot ledger and emit only the fields the local evaluator needs."""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

FIELDS = [
    "run_id",
    "pair_id",
    "arm",
    "intent",
    "platform",
    "version",
    "region",
    "consent_mode",
    "scheduled_at_utc",
    "truth_start_utc",
    "truth_end_utc",
    "visible_at_utc",
    "feed_at_utc",
    "read_at_utc",
    "sent_at_utc",
    "received_at_utc",
    "revoked_at_utc",
    "sku",
    "expected_total_krw",
    "observed_sku",
    "observed_total_krw",
    "stock",
    "qualifies",
    "evidence_status",
    "read_count",
    "notes_code",
]
PER_RECEIPT = {
    "received_at_utc",
    "observed_sku",
    "observed_total_krw",
    "sent_at_utc",
    "read_at_utc",
    "notes_code",
}
TIMESTAMP = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?:\.[0-9]{1,6})?(?:Z|\+00:00)"
)
MINUTE = timedelta(minutes=1)


class InvalidLedger(ValueError):
    """Use fixed field names and record numbers, never raw values or filenames."""


def require(ok, index, description):
    if not ok:
        raise InvalidLedger(f"Record {index}: {description}")


def integer(text, index, field, minimum=0):
    require(re.fullmatch(r"[0-9]{1,16}", text), index, "invalid " + field)
    value = int(text)
    require(minimum <= value <= 2**53 - 1, index, "out-of-range " + field)
    return value


def timestamp(text, index, field):
    require(TIMESTAMP.fullmatch(text), index, "expected UTC " + field)
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        raise InvalidLedger(f"Record {index}: invalid {field}") from None


def parse_row(row, index):
    """Return a fresh evaluator row, or None for a declared unsupported interface."""
    status = row["evidence_status"]
    require(
        status in {"received", "silent", "unknown", "unsupported"},
        index,
        "expected received, silent, unknown or unsupported",
    )
    for name in ("run_id", "sku", "observed_sku"):
        value = row[name]
        require(
            value == value.strip() and value.isprintable(), index, "invalid " + name
        )
    require(row["run_id"], index, "missing run_id")
    times = {
        k: timestamp(v, index, k) for k, v in row.items() if k.endswith("_utc") and v
    }
    read_count = None
    if row["read_count"]:
        read_count = integer(row["read_count"], index, "read_count")
    recorded = [
        row[k] for k in ("received_at_utc", "observed_sku", "observed_total_krw")
    ]
    if status == "received":
        require(all(recorded), index, "incomplete receipt")
    else:
        require(not any(recorded), index, "receipt conflicts with evidence_status")
    if status == "unsupported":
        require(not row["sent_at_utc"], index, "send conflicts with unsupported status")
        return None

    require(row["sku"], index, "missing sku")
    mode = row["consent_mode"]
    require(
        row["intent"] in {"watch", "interest", "browse"}
        and (mode == row["intent"] or (mode == "revoked" and row["intent"] == "watch")),
        index,
        "intent and consent_mode disagree",
    )
    for field in ("qualifies", "stock"):
        require(
            row[field] in {"true", "false"},
            index,
            "expected true or false for " + field,
        )
    qualifies = row["qualifies"] == "true"
    require(
        not qualifies or row["stock"] == "true",
        index,
        "out-of-stock offer cannot qualify",
    )
    total = integer(row["expected_total_krw"], index, "expected_total_krw", 1)
    start, end = times.get("truth_start_utc"), times.get("truth_end_utc")
    require(
        start and end and end > start and not (end - start) % MINUTE,
        index,
        "expected a positive whole-minute truth window",
    )
    read = times.get("read_at_utc")
    if read is not None and start <= read < end:
        require(read_count != 0, index, "in-window read conflicts with zero read_count")
    revoked = times.get("revoked_at_utc")
    if mode == "revoked":
        require(
            revoked and revoked <= start,
            index,
            "need revocation at or before window start",
        )
    elif revoked:
        require(
            mode == "watch" and revoked >= end,
            index,
            "split window at revocation and check consent_mode",
        )

    receipts = None if status == "unknown" else []
    if status == "received":
        at = times["received_at_utc"]
        require(
            not revoked or (at >= revoked) == (mode == "revoked"),
            index,
            "assign receipt to the correct permission segment",
        )
        require(
            "sent_at_utc" not in times or times["sent_at_utc"] <= at,
            index,
            "receipt precedes send",
        )
        amount = integer(row["observed_total_krw"], index, "observed_total_krw")
        # Equality and elapsed minutes suffice. No raw variant or absolute clock leaves.
        receipts.append(
            {
                "at": (at - start) // MINUTE,
                "sku": "target" if row["observed_sku"] == row["sku"] else "other",
                "total": amount,
            }
        )
    return {
        "mode": mode,
        "qualifies": qualifies,
        "sku": "target",
        "total": total,
        "window": (end - start) // MINUTE,
        "receipts": receipts,
    }


def read_windows(stream):
    """Buffer input until the entire ledger passes validation. No partial output."""
    reader = csv.reader(stream, strict=True)
    header = next(reader, [])
    require(header == FIELDS, 0, "use the exact observations.csv header")
    by_run, seen_times = {}, set()
    output, windows = [], []
    excluded = 0
    for index, values in enumerate(reader, start=1):
        require(index <= 50000, index, "too many records")
        require(len(values) == len(FIELDS), index, "incorrect column count")
        row = dict(zip(FIELDS, values))
        item = parse_row(row, index)
        key = row["run_id"]
        context = tuple(row[k] for k in FIELDS if k not in PER_RECEIPT)
        if row["evidence_status"] == "received":
            receipt = timestamp(row["received_at_utc"], index, "received_at_utc")
            require(
                (key, receipt) not in seen_times,
                index,
                "ambiguous repeated receipt time",
            )
            seen_times.add((key, receipt))
        if key in by_run:
            prior_context, prior_item = by_run[key]
            require(
                context == prior_context and row["evidence_status"] == "received",
                index,
                "conflicting or repeated observation",
            )
            prior_item["receipts"].extend(item["receipts"])
            continue
        by_run[key] = context, item
        windows.append((row, item))
        if item is None:
            excluded += 1
            continue
        require(len(output) < 10000, index, "evaluator limit exceeded")
        item["id"] = f"R{len(output) + 1:05d}"
        output.append(item)

    if not output:
        raise InvalidLedger(f"No evaluable windows. Unsupported windows: {excluded}.")
    return output, excluded, windows


def convert(stream):
    output, excluded, _ = read_windows(stream)
    return output, excluded


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ledger", type=Path, help="UTF-8 pilot CSV")
    args = parser.parse_args()
    try:
        with args.ledger.open(encoding="utf-8-sig", newline="") as source:
            rows, skipped = convert(source)
    except InvalidLedger as exc:
        print(exc, file=sys.stderr)
        return 2
    except (csv.Error, OSError, UnicodeError):
        print(
            "Cannot read ledger. Check file access, UTF-8 and CSV structure.",
            file=sys.stderr,
        )
        return 2
    print(
        f"Windows: {len(rows)}. Unknown: {sum(r['receipts'] is None for r in rows)}. "
        f"Unsupported (excluded): {skipped}.",
        file=sys.stderr,
    )
    print(json.dumps(rows, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
