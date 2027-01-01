"""Compare eight UTC daily guest totals, retaining gaps. Offline, no delivery."""

import argparse
import json
import re
import sys
from datetime import date
from pathlib import Path

HEADER = "day,shop,sku,zone,total_krw,available"
NAME = r"[A-Za-z0-9][A-Za-z0-9._-]{0,47}"
LIMIT = 4 * 1024 * 1024
MAX_ROWS = 25000


def need(ok):
    if not ok:
        raise ValueError("Check date, scope, price, availability and duplicate days")


def amount(val):
    return type(val) is int and 1 <= val <= 999999999


def parse(raw):
    need(type(raw) is bytes and 0 < len(raw) <= LIMIT)
    lines = (
        raw.decode("utf-8-sig")
        .replace("\r\n", "\n")
        .removesuffix("\n")
        .split("\n", MAX_ROWS + 1)
    )
    need(lines[0] == HEADER and 2 <= len(lines) <= MAX_ROWS + 1)
    scope = None
    days = {}
    for line in lines[1:]:
        stamp, shop, sku, zone, total, available = line.split(",", 5)
        need(re.fullmatch(r"20[0-9]{2}-[0-9]{2}-[0-9]{2}", stamp))
        d = date.fromisoformat(stamp).toordinal()
        need(
            re.fullmatch(NAME, shop)
            and re.fullmatch(NAME, sku)
            and re.fullmatch("[0-9]{5}", zone)
        )
        need(re.fullmatch("[1-9][0-9]{0,8}", total) and available in ("0", "1"))
        scope = scope or (shop, zone)
        table = days.setdefault(d, {})
        need(scope == (shop, zone) and sku not in table)
        table[sku] = int(total) if available == "1" else None
    need(max(days) - min(days) < 8)
    return scope, days


def values(days, sku, today):
    return [days.get(d, {}).get(sku) for d in range(today - 7, today + 1)]


def carry(past):
    out = []
    last = None
    for x in past:
        if x is not None:
            last = x
        out.append(last)
    return out


def decision(past, today, cap, minimum):
    need(amount(cap) and amount(minimum) and len(past) == 7)
    need(all(x is None or amount(x) for x in [*past, today]))
    if today is None:
        return "unavailable"
    if today > cap or (past[-1] is not None and past[-1] <= cap):
        return "skip"
    known = [x for x in past if x is not None]
    high = sum(x >= today + minimum for x in known)
    if len(known) - high >= 3:
        return "skip"
    return "candidate" if past[-1] is not None and high >= 5 else "hold"


def exercise(raw, cap, minimum):
    _, days = parse(raw)
    today = max(days)
    result = []
    for sku in sorted({sku for table in days.values() for sku in table}):
        *past, now = values(days, sku, today)
        result.append(
            [
                sku,
                decision(past, now, cap, minimum),
                decision(carry(past), now, cap, minimum),
            ]
        )
    return result


def read(path):
    with path.open("rb") as stream:
        return stream.read(LIMIT + 1)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("csv", type=Path)
    cli.add_argument("--cap", type=int, required=True)
    cli.add_argument("--minimum", type=int, required=True)
    cli.add_argument("--as-of", required=True)
    args = cli.parse_args()
    try:
        raw = read(args.csv)
        scope, days = parse(raw)
        need(date.fromordinal(max(days)).isoformat() == args.as_of)
        checks = exercise(raw, args.cap, args.minimum)
        print(
            json.dumps(
                {
                    "scope": scope,
                    "asOf": args.as_of,
                    "columns": ["sku", "observed", "unsafeCarry"],
                    "rows": checks,
                    "sent": 0,
                    "orders": 0,
                },
                separators=(",", ":"),
            )
        )
        return 0
    except (OSError, ValueError):
        print('{"status":"hold"}', file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
