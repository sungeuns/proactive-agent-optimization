"""Exchange a local array of public sale deadline corrections. No accounts or network."""

import argparse
import json
import re
from datetime import date
from pathlib import Path

from .end_patch import apply, encode, require, size, variants


def load(path):
    require(path.is_file())
    with path.open("rb") as stream:
        data = stream.read(2_000_001)
    require(len(data) <= 2_000_000)
    return json.loads(data)


def ordinal(text):
    require(type(text) is str and re.fullmatch("[0-9]{4}-[0-9]{2}-[0-9]{2}", text))
    return date.fromisoformat(text).toordinal()


def label(text):
    require(type(text) is str and re.fullmatch("[a-zA-Z0-9._-]{1,64}", text))
    return text


def snapshot(data):
    require(type(data) is list and len(data) == 3)
    branch, day, entries = data
    require(type(entries) is list and len(entries) <= 10000)
    rows = {}
    for row in entries:
        require(type(row) is list and len(row) == 4)
        key, start, end, terms = row
        require(type(key) is int and 0 <= key < 2**53 and key not in rows)
        first, last = ordinal(start), ordinal(end)
        # A same-day sale has no whole days. Keep it out of timed eligibility.
        require(first <= last)
        rows[key] = (first, last, label(terms))
    return label(branch), ordinal(day), rows


def baseline(data, today):
    branch, before, rows = snapshot(data)
    require(before < today)
    retained = [
        [i, a, b, t]
        for i, (a, b, t) in sorted(rows.items())
        if a <= before and today < b
    ]
    return branch, before, today, retained


def publish(previous, current):
    branch, today, entries = snapshot(current)
    source = baseline(previous, today)
    require(source[0] == branch)
    answer = []
    for key, start, _, terms in source[3]:
        item = entries.get(key)
        answer.append(
            item[1]
            if item and item[0] < item[1] and (item[0], item[2]) == (start, terms)
            else None
        )
    return min(variants(*source, answer).values(), key=size)


def review(previous, packet, today, lead):
    require(type(lead) is int and 0 <= lead <= 365)
    base = baseline(previous, today)
    values = apply(*base, packet)
    limit = today + lead
    changes = []
    for row, end in zip(base[3], values, strict=True):
        if end == row[2]:
            continue
        if end is None:
            changes.append([row[0], "verify", None])
            continue
        status = (
            "gained"
            if row[2] <= limit < end
            else "lost"
            if end <= limit < row[2]
            else "changed"
        )
        changes.append([row[0], status, date.fromordinal(end).isoformat()])
    return {"compared": len(values), "changes": changes}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    jobs = cli.add_subparsers(required=True, dest="action")
    seller = jobs.add_parser(
        "publish", help="write one branch comparison to standard output"
    )
    seller.add_argument("before", type=Path)
    seller.add_argument("after", type=Path)
    client = jobs.add_parser(
        "review", help="review changes to the same public baseline"
    )
    client.add_argument("before", type=Path)
    client.add_argument("packet", type=Path)
    client.add_argument("--as-of", required=True)
    client.add_argument("--lead-days", type=int, default=7)
    args = cli.parse_args()
    try:
        before = load(args.before)
        if args.action == "publish":
            result = publish(before, load(args.after))
        else:
            result = review(
                before, load(args.packet), ordinal(args.as_of), args.lead_days
            )
    except (OSError, ValueError, TypeError, OverflowError, RecursionError):
        cli.error(
            "Cannot reconcile these snapshots. Check the branch, dates, rows and trusted source."
        )
    print(encode(result).decode("ascii"))


if __name__ == "__main__":
    main()
