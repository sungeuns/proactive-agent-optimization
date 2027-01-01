"""Local comparison on public prices. One row per complete release, including nulls."""

import csv
import io
import itertools
import json
import re
import sys
from pathlib import Path

LIMIT = 1 << 20


def need(ok):
    if not ok:
        raise ValueError("invalid local table")


def number(s):
    need(re.fullmatch("[1-9][0-9]{0,9}", s) and int(s) <= 3000000000)
    return int(s)


def parse(data):
    need(0 < len(data) <= LIMIT)
    text = data.decode("utf-8-sig").replace("\r\n", "\n")
    need("\r" not in text)
    rows = csv.reader(io.StringIO(text), strict=True)
    need(next(rows, None) == ["revision", "watched", "other", "wake"])
    values = []
    wake = []
    for i, (rev, a, b, w) in enumerate(rows, 1):
        need(rev == str(i) and i <= 4096 and w in ("0", "1"))
        if b:
            number(b)
        values.append(number(a) if a else None)
        if w == "1":
            wake.append(i)
    need(wake and wake[0] == 1 and wake[-1] == len(values))
    return values, wake


def compare(data, cap):
    need(type(cap) is int and 1 <= cap <= 3000000000)
    values, wake = parse(data)
    windows = []
    methods = {
        name: {"hits": 0, "missed": 0, "false": 0}
        for name in ("adjacent", "endpoints", "history")
    }
    for start, end in itertools.pairwise(wake):
        current = values[end - 1]
        endpoints = (
            values[start - 1] is not None
            and values[start - 1] > cap
            and current is not None
            and current <= cap
        )
        adjacent = end == start + 1 and endpoints
        entry = None
        for k in range(start, end):
            if values[k] is None or values[k] > cap:
                entry = None
            elif values[k - 1] is not None and values[k - 1] > cap:
                entry = k + 1
        windows.append(
            {
                "start": start,
                "end": end,
                "current": current,
                "entry": entry,
                "adjacent": adjacent,
                "endpoints": endpoints,
            }
        )
        for score, fired in zip(
            methods.values(), (adjacent, endpoints, entry is not None), strict=True
        ):
            if entry:
                score["hits" if fired else "missed"] += 1
            elif fired:
                score["false"] += 1
    return {
        "cap": cap,
        "revisions": len(values),
        "wakes": len(wake),
        "windows": windows,
        "methods": methods,
    }


if __name__ == "__main__":
    try:
        filename, limit = sys.argv[1:]
        with Path(filename).open("rb") as f:
            print(
                json.dumps(
                    compare(f.read(LIMIT + 1), number(limit)), separators=(",", ":")
                )
            )
    except (ValueError, OSError, csv.Error, OverflowError):
        sys.exit("Check CSV and cap.")
