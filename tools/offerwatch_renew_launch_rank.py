"""Offline 7-day product ranking for manual Launchpad review. No remote calls."""

import csv
import re
import sys
from hashlib import sha256

MAX_ROWS = 100_000
MAX_LINE = 64
MAX_ID = 2_147_483_647
MAX_LIMIT = 1000
USAGE = "Usage: shortlist --limit N < views.csv (1 to 1000, id,views header)"


def _record(raw):
    # One short physical line per record. No multiline fields are needed.
    if len(raw) > MAX_LINE:
        raise ValueError
    return next(csv.reader([raw.decode("ascii")], strict=True))


def _key(pair):
    product, views = pair
    # Keep ties identical to optional.catch_renew_launch_history.rank.
    return -views, sha256(f"OfferWatchLaunch/379/{product}".encode()).digest()


def shortlist(stream, limit):
    if type(limit) is not int or not 1 <= limit <= MAX_LIMIT:
        raise ValueError
    header = stream.readline(MAX_LINE + 1)
    if _record(header.removeprefix(b"\xef\xbb\xbf")) != ["id", "views"]:
        raise ValueError
    rows = {}
    while raw := stream.readline(MAX_LINE + 1):
        if len(rows) >= MAX_ROWS:
            raise ValueError
        product, views = _record(raw)
        if not re.fullmatch(r"[1-9][0-9]{0,9}", product) or not re.fullmatch(
            r"0|[1-9][0-9]{0,11}", views
        ):
            raise ValueError
        number = int(product)
        if number > MAX_ID or number in rows:
            raise ValueError
        rows[number] = int(views)
    selected = [p for p, v in sorted(rows.items(), key=_key)[:limit] if v]
    if not selected:
        raise ValueError
    return selected


def main(args):
    if args in (["--help"], ["-h"]):
        print(USAGE)
        return 0
    if (
        len(args) != 2
        or args[0] != "--limit"
        or not re.fullmatch(r"[1-9][0-9]{0,3}", args[1])
        or int(args[1]) > MAX_LIMIT
    ):
        print(USAGE, file=sys.stderr)
        return 2
    try:
        selected = shortlist(sys.stdin.buffer, int(args[1]))
    except (csv.Error, ValueError, OSError):
        print(
            "Expected id,views CSV with unique positive product IDs, "
            "at least one positive view count and at most 100000 rows.",
            file=sys.stderr,
        )
        return 2
    print(",".join(map(str, selected)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
