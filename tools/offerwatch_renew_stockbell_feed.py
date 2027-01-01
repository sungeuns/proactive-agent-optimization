"""Compare two trusted local KRW inventory snapshots. No live quote or notification."""

import csv
import io
import json
import re
import sys
import time
from pathlib import Path

LIMIT = 2 * 1024 * 1024
MAX_ROWS = 10000
LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
AVAILABILITY = {"in_stock", "out_of_stock", "preorder", "backorder", "", "unknown"}
META = ["store", "market", "key", "revision", "observed_ms"]
COLUMNS = ["id", "availability", "price"]


def need(ok, reason):
    if not ok:
        raise ValueError(reason)


def number(value, upper):
    need(
        re.fullmatch(r"[1-9][0-9]{0,14}", value) and int(value) <= upper,
        "invalid positive integer",
    )
    return int(value)


def price(text):
    if not text:
        return None
    need(text.endswith(" KRW"), "expected a whole KRW price or a blank")
    return number(text[:-4], 3000000000)


def parse(raw):
    """The first two rows describe the whole snapshot, not an individual item."""
    need(
        type(raw) is bytes and 0 < len(raw) <= LIMIT,
        "expected up to 2 MiB per snapshot",
    )
    stream = io.StringIO(raw.decode("utf-8-sig"), newline="")
    rows = csv.reader(stream, strict=True)
    need(next(rows, []) == META, "missing metadata header")
    meta = next(rows, [])
    need(
        len(meta) == 5 and all(LABEL.fullmatch(x) for x in meta[:3]),
        "invalid store, market or key",
    )
    rev = number(meta[3], 2147483647)
    at = number(meta[4], 253402300799999)
    need(next(rows, []) == COLUMNS, "expected id,availability,price")
    items = {}
    aliases = set()
    for row in rows:
        try:
            need(len(items) < MAX_ROWS and len(row) == 3, "row size or count")
            sku, state, amount = row
            need(
                LABEL.fullmatch(sku) and sku.lower() not in aliases,
                "missing, unsafe or duplicate id",
            )
            need(state in AVAILABILITY, "unsupported availability")
            aliases.add(sku.lower())
            items[sku] = (state, price(amount))
        except ValueError as exc:
            raise ValueError(f"row {rows.line_num}: {exc}") from exc
    need(items, "empty snapshot")
    return meta[:3], rev, at, items


def classify(old, new):
    if old is None:
        return "first"
    if new is None:
        return "missing"
    before, past = old
    current, amount = new
    known = {"in_stock", "out_of_stock"}
    if before not in known or current not in known:
        return "unverified"
    if current == "in_stock":
        if amount is None:
            return "unverified"
        if before == "out_of_stock":
            return "candidates"
        if past is None:
            return "unverified"
        if past != amount:
            return "priceOnly"
    return "other"


def checked(raw, which):
    try:
        return parse(raw)
    except (UnicodeError, csv.Error) as error:
        raise ValueError(f"{which}: malformed UTF-8 CSV") from error
    except ValueError as error:
        raise ValueError(f"{which}: {error}") from error


def compare(previous, current, *, now=None):
    """Accept historical evidence without assigning it a new publication time."""
    source, rev, then, left = checked(previous, "previous")
    target, next_rev, at, right = checked(current, "current")
    if now is None:
        now = time.time_ns() // 1000000
    need(source == target, "different store, market or key")
    need(next_rev == rev + 1, "revisions must be consecutive")
    need(
        type(now) is int and then < at <= now,
        "invalid observation order or future time",
    )
    ids = left.keys() | right.keys()
    need(
        len({s.lower() for s in ids}) == len(ids),
        "inconsistent id spelling across snapshots",
    )
    groups = {
        k: []
        for k in ("candidates", "first", "unverified", "priceOnly", "missing", "other")
    }
    missed = []
    for sku in sorted(ids):
        bucket = classify(left.get(sku), right.get(sku))
        groups[bucket].append(sku)
        if bucket == "candidates" and (
            left[sku][1] is None or right[sku][1] >= left[sku][1]
        ):
            missed.append(sku)
    return {
        "use": "recheck-only",
        "scope": dict(zip(META[:3], source, strict=True)),
        "revisions": [rev, next_rev],
        "observed_ms": [then, at],
        **groups,
        "missedByPriceDrop": missed,
    }


def read(path):
    source = Path(path)
    need(source.is_file(), "expected a local CSV file")
    with source.open("rb") as handle:
        return handle.read(LIMIT + 1)


def main():
    if len(sys.argv) != 3:
        sys.exit("Usage: feed.py previous.csv current.csv")
    try:
        result = compare(read(sys.argv[1]), read(sys.argv[2]))
    except OSError:
        sys.exit("Cannot read local snapshots")
    except ValueError as error:
        sys.exit(f"Rejected snapshots: {error}")
    print(json.dumps(result, separators=(",", ":")))


if __name__ == "__main__":
    main()
