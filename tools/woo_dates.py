"""Review WooCommerce 11.4 sale CSV times locally and optionally emit a UTC projection."""

import argparse
import csv
import io
import json
import re
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

HEADER = ("SKU", "Date sale price starts", "Date sale price ends")
LIMIT = 2 * 1024 * 1024
ISO = re.compile(
    r"([0-9]{4}-[0-9]{2}-[0-9]{2})[T ]([0-9]{2}:[0-9]{2})(:[0-9]{2})?(Z|[+-][0-9]{2}:?[0-9]{2})?"
)
UTC = timezone.utc


class Invalid(ValueError):
    """Fixed diagnostics. No product, input path, or cell contents."""


def wall(naive, zone):
    times = set()
    for fold in (0, 1):
        instant = naive.replace(tzinfo=zone, fold=fold).astimezone(UTC)
        if instant.astimezone(zone).replace(tzinfo=None) == naive:
            times.add(instant)
    if len(times) != 1:
        raise Invalid("ambiguous or nonexistent local time, supply an explicit offset")
    return times.pop()


def canonical(value, zone, *, end=False):
    try:
        if value == "" and end:
            return "", "open"
        if re.fullmatch(r"[1-9][0-9]{8,9}", value):
            at = datetime.fromtimestamp(int(value), UTC)
            kind = "epoch"
        elif re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
            naive = datetime.fromisoformat(value)
            if end:
                naive = naive.replace(hour=23, minute=59, second=59)
            at = wall(naive, zone)
            kind = "date"
        else:
            match = ISO.fullmatch(value)
            if not match:
                raise Invalid("unsupported date or missing start")
            day, minute, seconds, offset = match.groups()
            local = datetime.fromisoformat(day + "T" + minute + (seconds or ":00"))
            if offset:
                offset = "+0000" if offset == "Z" else offset.replace(":", "")
                h, m = int(offset[1:3]), int(offset[3:])
                if m >= 60 or h * 60 + m > 840 or offset == "-0000":
                    raise Invalid("invalid or unknown time offset")
                shift = timedelta(
                    minutes=(1 if offset[0] == "+" else -1) * (60 * h + m)
                )
                at = local.replace(tzinfo=timezone(shift)).astimezone(UTC)
                kind = "absolute"
            else:
                at = wall(local, zone)
                kind = "local"
        if not 2000 <= at.year <= 2099:
            raise Invalid("expected a UTC year between 2000 and 2099")
        return at.strftime("%Y-%m-%dT%H:%M:%SZ"), kind
    except Invalid:
        raise
    except (OverflowError, OSError, ValueError):
        raise Invalid("invalid calendar value") from None


def review(raw, zone_name):
    if len(raw) > LIMIT:
        raise Invalid("input exceeds 2 MiB")
    if not re.fullmatch(r"[A-Za-z0-9_+/-]{1,64}", zone_name) or zone_name.startswith(
        ("posix/", "right/", "localtime")
    ):
        raise Invalid("expected a named store time zone")
    try:
        zone = ZoneInfo(zone_name)
    except (ZoneInfoNotFoundError, ValueError):
        raise Invalid("unknown store time zone") from None
    try:
        source = csv.reader(
            io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True
        )
        if tuple(next(source, ())) != HEADER:
            raise Invalid("expected the three WooCommerce columns in the example order")
        dest = io.StringIO(newline="")
        writer = csv.writer(dest, lineterminator="\n")
        writer.writerow(HEADER)
        seen = set()
        counts = Counter()
        changed = 0
        for i, row in enumerate(source, 2):
            if i > 10001 or len(row) != 3:
                raise Invalid(
                    f"row {i}, expected three cells and up to 10,000 products"
                )
            sku, start, end = row
            if (
                not re.fullmatch("[A-Za-z0-9][A-Za-z0-9._-]{0,63}", sku)
                or sku.lower() in seen
            ):
                raise Invalid(f"row {i}, unsupported or duplicate SKU")
            seen.add(sku.lower())
            try:
                first, a = canonical(start, zone)
                last, b = canonical(end, zone, end=True)
                if last and last <= first:
                    raise Invalid("end must follow start")
            except Invalid as e:
                raise Invalid(f"row {i}, {e}") from None
            counts.update([a, b])
            changed += int(start != first or end != last)
            writer.writerow((sku, first, last))
        if not seen:
            raise Invalid("empty panel")
    except (csv.Error, UnicodeError):
        raise Invalid("expected a plain UTF-8 CSV file") from None
    return {
        "rows": len(seen),
        "rewritten": changed,
        "inputs": dict(counts),
        "store_zone": zone_name,
    }, dest.getvalue()


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, "Invalid arguments. See python3 -m tools.woo_dates --help.\n")


def main():
    parser = Parser(
        description=__doc__,
        allow_abbrev=False,
        epilog=(
            "Review counts before emitting to a NEW file. In WooCommerce 11.4.1 "
            "a blank end can preserve a previous end and unmatched SKUs can be "
            "skipped silently. Verify every ID and both times on a test store."
        ),
    )
    parser.add_argument("file", help="three-column CSV or - for stdin")
    parser.add_argument(
        "--zone",
        required=True,
        action="append",
        help="IANA zone of store-local entries",
    )
    parser.add_argument(
        "--emit", action="store_true", help="write bounded UTC CSV to stdout"
    )
    args = parser.parse_args()
    if len(args.zone) != 1:
        parser.error("expected one zone")
    try:
        if args.file == "-":
            raw = sys.stdin.buffer.read(LIMIT + 1)
        else:
            with Path(args.file).open("rb") as f:
                raw = f.read(LIMIT + 1)
        summary, output = review(raw, args.zone[0])
    except Invalid as e:
        parser.exit(2, f"Input rejected ({e}).\n")
    except OSError:
        parser.exit(2, "Could not read a local file.\n")
    if args.emit:
        if summary["inputs"].get("open"):
            parser.exit(2, "No CSV emitted. A blank end can retain an old sale end.\n")
        sys.stdout.buffer.write(output.encode("utf8"))
    else:
        print(json.dumps(summary, sort_keys=True))


if __name__ == "__main__":
    main()
