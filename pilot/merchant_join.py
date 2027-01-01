"""Compare an original plan to an independent observer's UTC snapshot offline."""

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path

from tools.woo_dates import HEADER

LIMIT = 16384
SKU = re.compile("[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
UTC = re.compile("20[0-9]{2}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")


class Invalid(ValueError):
    """Only fixed diagnostics, never input fields or local paths."""


def timestamp(value):
    if UTC.fullmatch(value):
        try:
            return datetime.strptime(value, "%Y-%m-%dT%H:%M:%S%z")
        except ValueError:
            pass
    raise Invalid("Expected a valid UTC timestamp with seconds and Z.")


def panel(raw):
    if len(raw) > LIMIT:
        raise Invalid("Expected at most 16 KiB per file.")
    try:
        text = raw.decode("utf-8-sig").replace("\r\n", "\n")
    except UnicodeDecodeError:
        raise Invalid("Expected UTF-8.") from None
    title, *rows = text.removesuffix("\n").split("\n")
    if title != ",".join(HEADER) or not 1 <= len(rows) <= 100:
        raise Invalid("Expected the three WooCommerce columns and 1–100 records.")
    seen = set()
    result = {}
    for row in rows:
        fields = row.split(",")
        sku = fields[0]
        if len(fields) != 3 or not SKU.fullmatch(sku) or sku.lower() in seen:
            raise Invalid("Expected three unquoted fields and unique valid SKUs.")
        seen.add(sku.lower())
        first, last = map(timestamp, fields[1:])
        if last <= first:
            raise Invalid("Expected the end after the start.")
        result[sku] = first, last
    return result


def compare(plan, saved, *, observed_rows, missing_rows=()):
    """Require independently confirmed scope. Data row 1 is CSV line 2."""
    expected, observed = panel(plan), panel(saved)
    if type(observed_rows) is not int or observed_rows != len(expected):
        raise Invalid("Plan does not match the independently confirmed row count.")
    if observed.keys() - expected.keys():
        raise Invalid("Unexpected SKU or case mismatch in the saved snapshot.")
    absent = {i for i, sku in enumerate(expected, 1) if sku not in observed}
    if (
        any(type(i) is not int for i in missing_rows)
        or len(missing_rows) != len(absent)
        or set(missing_rows) != absent
    ):
        raise Invalid(
            "Incomplete scope. Independently check absent records and permissions."
        )
    issues = []
    for i, (sku, (start, end)) in enumerate(expected.items(), 1):
        if i in absent:
            cause, disjoint = "missing", None
        else:
            first, last = observed[sku]
            if (first, last) == (start, end):
                continue
            if first == start:
                cause = "end_only"
            elif last == end:
                cause = "start_only"
            elif first - start == last - end:
                cause = "shifted"
            else:
                cause = "both"
            # WooCommerce includes both endpoints at one-second resolution.
            disjoint = first > end or last < start
        issues.append({"plan_row": i, "cause": cause, "disjoint": disjoint})
    return {
        "scope": "observer_csv_only",
        "checked_rows": len(expected),
        "issues": issues,
    }


def read(path):
    if path.name.lower() in {"key.csv", "import.csv"} or not path.is_file():
        raise Invalid("Use a plan and a separate observer snapshot.")
    with path.open("rb") as stream:
        return stream.read(LIMIT + 1)


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, "Invalid arguments. See python3 -m pilot.merchant_join --help.\n")


def position(value):
    if not re.fullmatch(r"[1-9][0-9]?|100", value):
        raise ValueError("Invalid row number.")
    return int(value)


def main():
    parser = Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument("plan", type=Path)
    parser.add_argument("saved", type=Path)
    parser.add_argument(
        "--observed-rows",
        type=position,
        required=True,
        help="independently confirmed scope including verified absences (1–100)",
    )
    parser.add_argument(
        "--missing-rows",
        default=(),
        type=lambda s: tuple(map(position, s.split(","))),
        help="confirmed absences only, e.g. 2,7 (first plan record is 1)",
    )
    args = parser.parse_args()
    try:
        if args.plan.samefile(args.saved):
            raise Invalid("Plan and snapshot must be independent files.")
        result = compare(
            read(args.plan),
            read(args.saved),
            observed_rows=args.observed_rows,
            missing_rows=args.missing_rows,
        )
    except Invalid as exc:
        print(exc, file=sys.stderr)
        return 2
    except (OSError, ValueError):
        print("Cannot read the two local CSV files.", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
