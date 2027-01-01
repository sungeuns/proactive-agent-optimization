"""Package the current price with explicit closed price periods for the same scope.

Prior rows must be actual effective periods, never predicted sale windows.
One item, route, UTC day and merchant. No upload or delivery.
"""

import argparse
import re
import sys
from datetime import date
from pathlib import Path

if not __package__:
    sibling = Path(__file__).resolve().with_name("OfferWatch-Intraday.pyz")
    if not sibling.is_file():
        raise SystemExit("Extract feed.py beside OfferWatch-Intraday.pyz")
    sys.path.insert(0, str(sibling))

from tools import offerwatch_renew_intraday_agent as agent

HEADER = "shop,sku,zone,revision,from_ms,until_ms,unit_krw,shipping_krw,available"
LIMIT = 2 * 1024**2
need = agent.need


def number(x):
    need(re.fullmatch(r"0|[1-9][0-9]{0,14}", x))
    return int(x)


def parse(raw):
    need(type(raw) is bytes and 0 < len(raw) <= LIMIT)
    header, *lines = (
        raw.decode("utf-8-sig")
        .replace("\r\n", "\n")
        .removesuffix("\n")
        .split("\n", 10002)
    )
    need(header == HEADER and 1 <= len(lines) <= 10001)
    key = None
    periods = []
    previous = None
    origin = None
    for line in lines:
        shop, sku, zone, rev, start, end, unit, shipping, stock = line.split(",", 8)
        scope = [shop, sku, zone]
        agent.a.scope(scope)
        rev, start, end, unit, shipping, stock = map(
            number, (rev, start, end, unit, shipping, stock)
        )
        key = key or scope
        if origin is None:
            origin = start - start % agent.a.DAY
            need(946684800000 <= origin < 4102444800000)
        need(key == scope and rev > 0 and origin <= start < end <= origin + agent.a.DAY)
        need(unit > 0 and 1 <= unit + shipping <= 999999999 and stock in (0, 1))
        if previous:
            last_rev, begin, stop, total, available = previous
            need(rev == last_rev + 1 and start >= stop)
            periods.append([begin - origin, stop - origin, total, available])
        previous = rev, start, end, unit + shipping, stock
    rev, start, end, total, available = previous
    return [*key, rev, start, end, available, total], periods


def compile_offer(raw, day, minimum, fmt, full=False):
    row, periods = parse(raw)
    agent.spans.bounded(minimum, 1)
    utc = date.fromordinal(date(1970, 1, 1).toordinal() + row[4] // agent.a.DAY)
    need(day == utc.isoformat() and type(full) is bool)
    return agent.publish(row, periods, minimum, fmt, compact=not full)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--day", required=True)
    parser.add_argument("--minimum-ms", type=int, required=True)
    parser.add_argument("--format", choices=("html", "json"), required=True)
    parser.add_argument("--full", action="store_true")
    args = parser.parse_args()
    try:
        with args.file.open("rb") as f:
            raw = f.read(LIMIT + 1)
        body = compile_offer(raw, args.day, args.minimum_ms, args.format, args.full)
        sys.stdout.buffer.write(body)
        return 0
    except (OSError, ValueError):
        print('{"status":"hold"}', file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
