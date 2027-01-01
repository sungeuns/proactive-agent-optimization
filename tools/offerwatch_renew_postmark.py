"""Offline timing diagnosis for independently labelled offer observations."""

import json
import re
import sys
from pathlib import Path

HEADER = (
    "case,route,expected,saved_ms,deadline_ms,worker_ms,received_ms,http,"
    "cart_ms,shown_ms,last_ms,hidden_ms,screen"
)
LIMIT = 2 * 1024**2
MAX_ROWS = 10_000
READY_MS = 1420
VISIBLE_MS = 1000
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,47}")
UNIX_MS = re.compile(r"[1-9][0-9]{0,14}")
STAGES = ("worker_ms", "received_ms", "cart_ms", "shown_ms")
LAGS = {
    "saved_worker": ("saved_ms", "worker_ms"),
    "worker_received": ("worker_ms", "received_ms"),
    "received_cart": ("received_ms", "cart_ms"),
    "cart_shown": ("cart_ms", "shown_ms"),
    "saved_shown": ("saved_ms", "shown_ms"),
}


def _lines(raw):
    if type(raw) is not bytes or not 0 < len(raw) <= LIMIT:
        raise ValueError("Expected a CSV file of 1 to 2097152 bytes")
    data = raw.decode("utf-8-sig")
    if "\r" in data:
        if data.count("\r\n") != data.count("\n"):
            raise ValueError("Use LF or CRLF consistently")
        data = data.replace("\r\n", "\n")
    lines = data.removesuffix("\n").split("\n", MAX_ROWS + 1)
    if lines[0] != HEADER or not 2 <= len(lines) <= MAX_ROWS + 1:
        raise ValueError("Check the header and supply 1 to 10000 observations")
    return lines[1:]


def _parse(line, number):
    def check(ok, issue):
        if not ok:
            raise ValueError(f"Line {number} - {issue}")

    fields = HEADER.split(",")
    values = line.split(",", len(fields))
    check(len(values) == len(fields), "check column count")
    row = dict(zip(fields, values))
    for name in ("case", "route"):
        check(NAME.fullmatch(row[name]), f"invalid {name}")
    check(row["expected"] in ("", "1", "0"), "invalid expected")
    check(row["screen"] in ("shown", "quiet", "unknown"), "invalid screen")
    check(
        not row["http"] or re.fullmatch("[1-5][0-9]{2}", row["http"]),
        "invalid HTTP status",
    )
    previous = 0
    for key in fields:
        if not key.endswith("_ms"):
            continue
        value = row[key]
        if not value and key not in ("saved_ms", "deadline_ms"):
            row[key] = None
            continue
        check(UNIX_MS.fullmatch(value), f"invalid {key}")
        row[key] = int(value)
        if key == "deadline_ms":
            check(row[key] > row["saved_ms"], "deadline must follow save")
        else:
            check(row[key] >= previous, f"out of order at {key}")
            previous = row[key]
    for key in ("shown_ms", "last_ms", "hidden_ms"):
        check(
            (row[key] is not None) == (row["screen"] == "shown"), "check screen times"
        )
    return row


def _stats():
    return {
        "rows": 0,
        "expected": 0,
        "negative": 0,
        "unlabelled": 0,
        "correct": 0,
        "missed": 0,
        "wrong": 0,
        "quiet": 0,
        "unknown": 0,
        "unverified": 0,
        "late": 0,
        "short": 0,
        "headroom": {key: {"missing": 0, "late": 0, "ready": 0} for key in STAGES},
        "lags": {key: [] for key in LAGS},
    }


def _observe(stats, row):
    """Return the paired positive outcome. None excludes unassessable rows."""
    stats["rows"] += 1
    screen = row["screen"]
    if screen != "shown":
        stats[screen] += 1
    for key, (start, end) in LAGS.items():
        if row[start] is not None and row[end] is not None:
            stats["lags"][key].append(row[end] - row[start])
    if row["expected"] != "1":
        stats["negative" if row["expected"] == "0" else "unlabelled"] += 1
        stats["wrong"] += int(row["expected"] == "0" and screen == "shown")
        return None
    stats["expected"] += 1
    for key in STAGES:
        state = "missing"
        if row[key] is not None:
            state = "ready" if row["deadline_ms"] - row[key] >= READY_MS else "late"
        stats["headroom"][key][state] += 1
    if screen == "unknown":
        return None
    if screen == "quiet":
        stats["missed"] += 1
        return False
    late = row["hidden_ms"] >= row["deadline_ms"]
    short = row["last_ms"] - row["shown_ms"] < VISIBLE_MS
    stats["late"] += int(late)
    stats["short"] += int(short)
    if row["cart_ms"] is None:
        stats["unverified"] += 1
        return None
    stats["correct"] += int(not late and not short)
    return not late and not short


def _summary(samples):
    samples.sort()
    n = len(samples)
    return {
        "count": n,
        "median_ms": samples[(n - 1) // 2] if n else None,
        "p95_ms": samples[(95 * n - 1) // 100] if n else None,
        "max_ms": samples[-1] if n else None,
    }


def _pair(a, b, outcomes):
    # One fixed reference, so even a file with 10,000 routes is linear in rows.
    pair = {
        "a": a,
        "b": b,
        "comparable": 0,
        "both": 0,
        "a_only": 0,
        "b_only": 0,
        "neither": 0,
    }
    for case, right in outcomes[b].items():
        left = outcomes[a].get(case)
        if left is None or right is None:
            continue
        pair["comparable"] += 1
        category = ("neither", "b_only", "a_only", "both")[2 * left + right]
        pair[category] += 1
    return pair


def diagnose(raw: bytes) -> dict:
    """Validate a whole file before releasing aggregates. Never emit case IDs."""
    lines = _lines(raw)
    targets, routes, outcomes = {}, {}, {}
    for number, line in enumerate(lines, 2):
        row = _parse(line, number)
        route, case = row["route"], row["case"]
        target = (row["expected"], row["saved_ms"], row["deadline_ms"])
        if targets.setdefault(case, target) != target:
            raise ValueError(f"Line {number} - inconsistent case target or timing")
        if route not in routes:
            routes[route], outcomes[route] = _stats(), {}
        if case in outcomes[route]:
            raise ValueError(f"Line {number} - duplicate case and route")
        outcomes[route][case] = _observe(routes[route], row)
    for stats in routes.values():
        stats["lags"] = {
            key: _summary(samples) for key, samples in stats["lags"].items()
        }
    names = sorted(routes)
    return {
        "rows": len(lines),
        "cases": len(targets),
        "routes": {key: routes[key] for key in names},
        "pairs": [_pair(names[0], name, outcomes) for name in names[1:]],
    }


def main():
    if len(sys.argv) != 2:
        sys.exit("Usage: python3 -I -B -S diagnose.py FILE")
    try:
        with Path(sys.argv[1]).open("rb") as source:
            result = diagnose(source.read(LIMIT + 1))
    except OSError:
        sys.exit("Cannot read input file")
    except UnicodeError:
        sys.exit("Invalid UTF-8")
    except ValueError as error:
        sys.exit(str(error))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
