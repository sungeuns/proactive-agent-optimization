"""Add declared surcharges once to an unadjusted daily DAYBOOK CSV.

Every SKU needs an explicit amount, including zero. No cart or issuer checks.
"""

import argparse
import re
import sys
from datetime import date
from pathlib import Path

if __package__:
    from tools import offerwatch_renew_daybook as book
else:
    from importlib.util import module_from_spec, spec_from_file_location

    sibling = Path(__file__).resolve().with_name("prices.py")
    if not sibling.is_file():
        sibling = sibling.with_name("offerwatch_renew_daybook.py")
    spec = spec_from_file_location("daybook_prices", sibling)
    book = module_from_spec(spec)
    spec.loader.exec_module(book)

HEADER = "day,shop,sku,zone,extra_krw"
need = book.need


def lines(raw):
    return (
        raw.decode("utf-8-sig")
        .replace("\r\n", "\n")
        .removesuffix("\n")
        .split("\n", book.MAX_ROWS + 1)
    )


def adjust(raw: bytes, extra: bytes, day: str) -> bytes:
    """Require a bijection between prices and same-day fees, preserving stock."""
    scope, days = book.parse(raw)
    need(len(days) == 1 and date.fromordinal(max(days)).isoformat() == day)
    products = days[max(days)]
    need(type(extra) is bytes and 0 < len(extra) <= book.LIMIT)
    header, *rows = lines(extra)
    need(header == HEADER and len(rows) == len(products))
    fees = {}
    for row in rows:
        stamp, shop, sku, zone, fee = row.split(",", 4)
        need(stamp == day and (shop, zone) == scope)
        need(sku in products and sku not in fees)
        need(re.fullmatch("0|[1-9][0-9]{0,8}", fee))
        fees[sku] = int(fee)
    result = [book.HEADER]
    # book.parse maps unavailable rows to None. Preserve their numeric price too.
    for row in lines(raw)[1:]:
        stamp, shop, sku, zone, total, available = row.split(",")
        revised = int(total) + fees[sku]
        need(book.amount(revised))
        result.append(f"{stamp},{shop},{sku},{zone},{revised},{available}")
    return ("\n".join(result) + "\n").encode("ascii")


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cli.add_argument("daily", type=Path)
    cli.add_argument("extras", type=Path)
    cli.add_argument("--day", required=True, help="Expected UTC date YYYY-MM-DD")
    args = cli.parse_args()
    try:
        output = adjust(book.read(args.daily), book.read(args.extras), args.day)
    except (OSError, ValueError):
        print('{"status":"hold","error":"check_daily_and_extras"}', file=sys.stderr)
        return 2
    sys.stdout.buffer.write(output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
