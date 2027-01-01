"""Offline seller/agent rehearsal. A cache lifetime can suggest a read, never a notification."""

import argparse
import json
import re
from datetime import timezone
from email.utils import formatdate, parsedate_to_datetime
from pathlib import Path

MAX = 4102444800


def require(ok):
    if not ok:
        raise ValueError(
            "Check public schedule, response headers and local constraints"
        )


def integer(value, lo, hi):
    require(type(value) is int and lo <= value <= hi)
    return value


def public_ttl(date, cap, approved_edges):
    """Only for a public, otherwise cacheable response. Dates are UTC Unix seconds."""
    integer(date, 1, MAX)
    integer(cap, 1, 86400)
    require(type(approved_edges) in (tuple, list) and len(approved_edges) <= 10000)
    edges = [integer(t, 1, MAX) for t in approved_edges]
    return min([cap] + [t - date for t in edges if t > date])


def header(ttl):
    return f"private, max-age={integer(ttl, 0, 86400)}, must-revalidate"


def http_epoch(value):
    require(isinstance(value, str) and len(value) == 29)
    try:
        t = parsedate_to_datetime(value)
        require(t.tzinfo == timezone.utc)
        epoch = integer(int(t.timestamp()), 1, MAX)
    except (TypeError, OverflowError, OSError) as exc:
        raise ValueError("Invalid Date") from exc
    require(formatdate(epoch, usegmt=True) == value)
    return epoch


def read_hint(control, date, age, sent_ms, received_ms):
    """Model a strict private-cache subset using RFC 9111 section 4.2.3."""
    require(isinstance(control, str) and len(control) <= 200)
    directives = [d.strip(" \t").lower() for d in control.split(",")]
    ttl = []
    for d in directives:
        if d in {"must-revalidate", "private", "public"}:
            continue
        m = re.fullmatch(r"max-age=([0-9]{1,5})", d)
        require(m)
        ttl.append(integer(int(m[1]), 0, 86400))
    require(
        len(ttl) == 1
        and len(set(directives)) == len(directives)
        and not {"public", "private"} <= set(directives)
    )
    epoch = http_epoch(date) * 1000
    require(isinstance(age, str) and re.fullmatch("[0-9]{1,10}", age))
    integer(sent_ms, 1, MAX * 1000)
    integer(received_ms, sent_ms, MAX * 1000)
    require(epoch <= received_ms)
    corrected = max(received_ms - epoch, int(age) * 1000 + received_ms - sent_ms)
    return max(0, ttl[0] * 1000 - corrected)


def plan(delay, received_ms, now_ms, floor_ms, cap_ms, until_ms, remaining):
    """Absolute local bounds. Delay is measured from the response, not from restart."""
    integer(received_ms, 1, MAX * 1000)
    integer(now_ms, received_ms, MAX * 1000)
    integer(floor_ms, 1, 86400000)
    integer(cap_ms, floor_ms, 86400000)
    integer(until_ms, 1, MAX * 1000)
    integer(remaining, 0, 10000)
    integer(delay, 0, 86400000)
    if remaining == 0:
        return {"status": "budget"}
    target = max(now_ms, received_ms + min(cap_ms, max(delay, floor_ms)))
    if target >= until_ms:
        return {"status": "expired"}
    return {"status": "recheck_only", "at_ms": target, "wait_ms": target - now_ms}


def simulate(row):
    fields = {
        "date",
        "control",
        "age",
        "sent_ms",
        "received_ms",
        "now_ms",
        "floor_ms",
        "cap_ms",
        "until_ms",
        "remaining",
    }
    require(isinstance(row, dict) and row.keys() == fields)
    delay = read_hint(
        **{k: row[k] for k in ("control", "date", "age", "sent_ms", "received_ms")}
    )
    limits = {k: row[k] for k in fields - {"control", "date", "age", "sent_ms"}}
    return {
        "fresh_remaining_ms": max(
            0, delay + row["received_ms"] - integer(row["now_ms"], 1, MAX * 1000)
        ),
        **plan(delay, **limits),
    }


def keep_regular(row, next_regular_ms):
    """Keep one already authorized regular read. Consider only earlier insertions."""
    result = simulate(row)
    t = integer(next_regular_ms, row["now_ms"], row["until_ms"] - 1)
    require(row["remaining"] >= 1 and t >= row["received_ms"] + row["floor_ms"])
    status = "keep_regular"
    times = [t]
    if result["status"] == "recheck_only" and result["at_ms"] < t:
        if row["remaining"] < 2:
            status = "reserved_budget"
        elif t - result["at_ms"] < row["floor_ms"]:
            status = "too_close"
        else:
            times.insert(0, result["at_ms"])
            status = "earlier_and_regular"
    return {"status": status, "recheck_only_ms": times}


def unique(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs))
    return result


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = cli.add_subparsers(dest="action", required=True)
    merchant = commands.add_parser("seller", allow_abbrev=False)
    merchant.add_argument(
        "--date", type=int, required=True, help="Unix seconds of the response"
    )
    merchant.add_argument(
        "--cap", type=int, required=True, help="permitted maximum lifetime in seconds"
    )
    merchant.add_argument(
        "--public-at",
        action="append",
        type=int,
        required=True,
        help="one approved public transition in Unix seconds, repeatable",
    )
    buyer = commands.add_parser("agent", allow_abbrev=False)
    buyer.add_argument("example", type=Path)
    buyer.add_argument(
        "--keep-ms",
        type=int,
        help="reserve one upcoming regular read within the same budget",
    )
    args = cli.parse_args()
    try:
        if args.action == "seller":
            ttl = public_ttl(args.date, args.cap, args.public_at)
            result = {
                "example_only": {
                    "Date": formatdate(args.date, usegmt=True),
                    "Cache-Control": header(ttl),
                }
            }
        else:
            with args.example.open("rb") as stream:
                raw = stream.read(8193)
            require(len(raw) <= 8192)
            row = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
            result = (
                simulate(row)
                if args.keep_ms is None
                else keep_regular(row, args.keep_ms)
            )
    except (ValueError, OSError, OverflowError, RecursionError):
        cli.error(
            "Unsupported inputs. No read planned. Check the UTC clock and cache policy."
        )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
