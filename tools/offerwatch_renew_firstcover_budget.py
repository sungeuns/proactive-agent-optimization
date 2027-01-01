"""Estimate simultaneous shipping support exposure from non-personal quote groups."""

import argparse
import csv
import io
import json
import re
import sys
from pathlib import Path

from . import offerwatch_renew_firstcover_gap as gap

number, need = gap.number, gap.need
COLUMNS = ["quoteKRW", "thresholdMaxKRW", "deliveryMaxKRW", "count"]
MAX = 4194304


def reserve(quote, high, fee):
    """Largest excess when 1 <= new subtotal <= quote, on a paid shipment."""
    number(quote, 10**10)
    number(high, 10**10)
    number(fee, 10**9, 0)
    if high == 1:
        return 0
    return max(0, min(quote, high - 1) + fee - quote)


def groups(raw):
    need(type(raw) is bytes and 0 < len(raw) <= MAX)
    reader = csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
    need(next(reader, None) == COLUMNS)
    for n, row in enumerate(reader, 1):
        need(n <= 100000 and len(row) == 4)
        need(all(re.fullmatch("0|[1-9][0-9]{0,9}", v) for v in row))
        q, h, f, count = map(int, row)
        number(count, 10**8)
        yield q, h, f, count


def audit(raw, stress=1):
    number(stress, 10**9, 0)
    rows = quotes = all_fees = at_risk = full = partial = stressed = short = 0
    for q, h, f, n in groups(raw):
        cost = reserve(q, h, f)
        worst = reserve(q, h + stress, f)
        rows += 1
        quotes += n
        all_fees += f * n
        if cost:
            full += f * n
            at_risk += n
        partial += cost * n
        stressed += worst * n
        if worst > cost:
            short += n
    need(rows > 0)
    return {
        "groups": rows,
        "quotes": quotes,
        "exposed": at_risk,
        "allFeesKRW": all_fees,
        "fullFeeOnExposedKRW": full,
        "partialExcessKRW": partial,
        "thresholdIncreaseKRW": stress,
        "higherExposureQuotes": short,
        "stressedExcessKRW": stressed,
        "additionalKRW": stressed - partial,
    }


def main():
    if sys.argv[1:2] in (["-h"], ["--help"]):
        print(
            "Use reserve for merchant CSV groups. Omit --file for a built-in example."
        )
    if sys.argv[1:2] != ["reserve"]:
        return gap.main()
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("reserve", choices=["reserve"])
    p.add_argument("--file", type=Path)
    p.add_argument(
        "--stress", type=int, default=1, help="Extra KRW on the free shipping threshold"
    )
    a = p.parse_args()
    try:
        raw = (
            ",".join(COLUMNS)
            + "\n110000,110000,5000,1\n114999,110000,5000,2\n115000,110000,5000,3\n"
        ).encode()
        if a.file:
            need(a.file.is_file() and not a.file.is_symlink())
            with a.file.open("rb") as f:
                raw = f.read(MAX + 1)
        print(json.dumps(audit(raw, a.stress)))
    except (OSError, ValueError, OverflowError, csv.Error):
        p.error("Check UTF-8 CSV columns, supported KRW ranges, and non-empty counts")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
