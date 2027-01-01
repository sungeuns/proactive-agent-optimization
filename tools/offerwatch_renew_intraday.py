"""Same-day price intervals. The user's limit and registration stay local."""

import argparse
import json
import re
import sys
from pathlib import Path

DAY = 86_400_000
HEADER = "start_ms,end_ms,total_krw,available"
LIMIT = 1024**2
MAX_ROWS = 10_000


def need(ok):
    if not ok:
        raise ValueError("Check ordering, scope and interval endpoints")


def bounded(v, low=0, high=DAY):
    need(type(v) is int and low <= v <= high)


def normalize(rows):
    need(type(rows) is list and len(rows) <= MAX_ROWS)
    out = []
    for row in rows:
        need(type(row) is list and len(row) == 4)
        start, end, total, stock = row
        bounded(start)
        bounded(end, start + 1)
        bounded(total, 1, 999_999_999)
        bounded(stock, 0, 1)
        if out:
            prev = out[-1]
            need(prev[1] <= start)
            if prev[1] == start and prev[2:] == row[2:]:
                prev[1] = end
                continue
        out.append(row.copy())
    return out


def parse(raw):
    need(type(raw) is bytes and 0 < len(raw) <= LIMIT)
    lines = (
        raw.decode("utf-8-sig")
        .replace("\r\n", "\n")
        .removesuffix("\n")
        .split("\n", MAX_ROWS + 1)
    )
    need(2 <= len(lines) <= MAX_ROWS + 1 and lines[0] == HEADER)
    rows = []
    for line in lines[1:]:
        fields = line.split(",", 4)
        need(
            len(fields) == 4
            and all(re.fullmatch("0|[1-9][0-9]{0,8}", x) for x in fields)
        )
        rows.append([int(x) for x in fields])
    return normalize(rows)


def select(rows, minimum):
    """Later qualifying intervals at equal/higher totals dominate earlier ones."""
    bounded(minimum, 1)
    result = []
    high = 0
    for row in reversed(normalize(rows)):
        start, end, total, stock = row
        if stock and end - start >= minimum and total > high:
            result.append(row)
            high = total
    return result[::-1]


def matches(rows, registration, minimum, cap):
    bounded(registration)
    bounded(minimum, 1)
    bounded(cap, 1, 999_999_999)
    return any(
        stock and price > cap and end - max(start, registration) >= minimum
        for start, end, price, stock in normalize(rows)
    )


def exercise(raw, registration, minimum, cap):
    rows = parse(raw)
    kept = select(rows, minimum)
    bounded(registration)
    bounded(cap, 1, 999_999_999)
    active = 100000 <= cap
    return {
        "current": active,
        "touch": active and matches(rows, registration, 1, cap),
        "full": active and matches(rows, registration, minimum, cap),
        "compact": active and matches(kept, registration, minimum, cap),
        "kept": kept,
    }


def read(path):
    with path.open("rb") as f:
        return f.read(LIMIT + 1)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("file", type=Path)
    p.add_argument("--registration-ms", type=int, required=True)
    p.add_argument("--minimum-ms", type=int, required=True)
    p.add_argument("--cap", type=int, required=True)
    args = p.parse_args()
    try:
        print(
            json.dumps(
                exercise(
                    read(args.file), args.registration_ms, args.minimum_ms, args.cap
                ),
                separators=(",", ":"),
            )
        )
        return 0
    except (ValueError, OSError):
        print('{"status":"hold"}', file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
